"""Deterministic Compute Decision Engine — classify ESQL into ordered operation graphs."""
from __future__ import annotations

import re
from typing import Any

from migration.iib.generators.dataweave_generator import DataWeaveGenerator
from migration.iib.generators.esql_resolver import ESQLResolver, ResolvedESQL
from migration.iib.ir.iib_ir_models import (
    ComputeClassification,
    ComputeOperationGraph,
    ComputeSemanticOperation,
    ESQLStatement,
    MigrationProject,
    Node,
    ProcessorType,
)
from migration.iib.semantic.operation_graph_enricher import enrich_operation_graph

CREATE_TREE_KINDS = frozenset(
    {
        "CREATE_FIELD",
        "CREATE_LASTCHILD",
        "CREATE_FIRSTCHILD",
        "CREATE_NEXTSIBLING",
        "CREATE_PREVIOUSSIBLING",
        "CREATE_PARSE",
        "DELETE_FIELD",
    }
)


class ComputeDecisionEngine:
    """Resolve computeExpression → ESQL AST → semantic operations → ordered graph."""

    def __init__(self) -> None:
        self._dw = DataWeaveGenerator()

    def classify(self, node: Node, project: MigrationProject) -> ComputeOperationGraph:
        resolver = ESQLResolver(project)
        resolved = resolver.resolve_compute(node)
        if not resolved or not resolved.statements:
            return self._fallback_graph(node)

        operations = self._build_operations(resolved)
        classifications = sorted({cls for op in operations for cls in op.classifications})
        mixed = len(classifications) > 1
        confidence = min((op.confidence for op in operations), default=0.5) if operations else 0.5

        graph = ComputeOperationGraph(
            node_id=node.id,
            node_name=node.name,
            esql_module=resolved.module.name,
            esql_routine=resolved.routine,
            esql_source_file=resolved.transformation.source_file,
            operations=operations,
            classifications=classifications,
            mixed_logic=mixed,
            confidence=confidence,
        )
        return enrich_operation_graph(
            graph,
            resolved.statements,
            module_name=resolved.module.name,
            routine_name=resolved.routine,
        )

    def _fallback_graph(self, node: Node) -> ComputeOperationGraph:
        op = ComputeSemanticOperation(
            operation_id="op_001",
            order=1,
            processor_type=ProcessorType.TRANSFORM.value,
            statement_kind="FALLBACK",
            source_text="No ESQL resolved — passthrough transform",
            classifications=[ComputeClassification.MAPPING.value],
            confidence=0.5,
            reason="No computeExpression ESQL body resolved",
            evidence="computeExpression missing or ESQL module not found",
            metadata={"fallback": True},
        )
        return ComputeOperationGraph(
            node_id=node.id,
            node_name=node.name,
            operations=[op],
            classifications=[ComputeClassification.MAPPING.value],
            mixed_logic=False,
            confidence=0.5,
        )

    def _build_operations(self, resolved: ResolvedESQL) -> list[ComputeSemanticOperation]:
        operations: list[ComputeSemanticOperation] = []
        mapping_buffer: list[tuple[int, ESQLStatement]] = []
        pending_error_if: tuple[int, ESQLStatement] | None = None
        skip_indices: set[int] = set()
        order = 0
        last_op_id: str | None = None

        def next_id() -> str:
            nonlocal order
            order += 1
            return f"op_{order:03d}"

        def add_operation(op: ComputeSemanticOperation) -> None:
            nonlocal last_op_id
            op.operation_id = next_id()
            op.order = len(operations) + 1
            if last_op_id:
                op.dependencies = [last_op_id]
            operations.append(op)
            last_op_id = op.operation_id

        def flush_mapping() -> None:
            nonlocal mapping_buffer
            if not mapping_buffer:
                return
            indices = [idx for idx, _ in mapping_buffer]
            statements = [stmt for _, stmt in mapping_buffer]
            output_type = self._dw.infer_output_type(statements)
            classifications = self._classify_mapping_statements(statements)
            add_operation(
                ComputeSemanticOperation(
                    operation_id=next_id(),
                    order=len(operations) + 1,
                    processor_type=ProcessorType.TRANSFORM.value,
                    statement_kind="MAPPING_BATCH",
                    source_index=indices[0],
                    source_text="; ".join((s.text or "")[:80] for s in statements[:3]),
                    classifications=classifications,
                    confidence=0.95,
                    reason="OutputRoot / control-flow mapping statements batched into DataWeave",
                    evidence=f"statements[{indices[0]}:{indices[-1] + 1}]",
                    metadata={
                        "statement_indices": indices,
                        "output_type": output_type,
                        "statements": statements,
                    },
                )
            )
            mapping_buffer = []

        for idx, statement in enumerate(resolved.statements):
            if idx in skip_indices:
                continue
            kind = (statement.kind or statement.statement_type or "").upper()

            if kind == "RAW":
                upper_text = (statement.text or "").strip().upper()
                if upper_text.startswith("TRACE"):
                    flush_mapping()
                    add_operation(self._classify_trace(idx, statement))
                    continue
                if upper_text.startswith("IF "):
                    next_stmt = resolved.statements[idx + 1] if idx + 1 < len(resolved.statements) else None
                    next_kind = (next_stmt.kind or next_stmt.statement_type or "").upper() if next_stmt else ""
                    if next_kind == "THROW":
                        flush_mapping()
                        synthetic_if = ESQLStatement(
                            statement_type="IF",
                            kind="IF",
                            text=statement.text or "",
                            condition=self._raw_if_condition(statement.text or ""),
                        )
                        add_operation(self._classify_split_if_throw(idx, synthetic_if, next_stmt))
                        skip_indices.add(idx + 1)
                        continue

            if kind == "IF":
                next_stmt = resolved.statements[idx + 1] if idx + 1 < len(resolved.statements) else None
                next_kind = (next_stmt.kind or next_stmt.statement_type or "").upper() if next_stmt else ""
                if next_kind == "THROW" or is_error_routing_if(statement):
                    flush_mapping()
                    combined = self._classify_split_if_throw(idx, statement, next_stmt)
                    add_operation(combined)
                    if next_kind == "THROW":
                        pending_error_if = None
                        skip_indices.add(idx + 1)
                    continue

            if kind == "DECLARE":
                variable = self._declare_variable(statement)
                if variable:
                    flush_mapping()
                    add_operation(self._classify_declare(idx, statement, variable))
                continue

            if kind == "PROPAGATE":
                flush_mapping()
                add_operation(self._classify_propagate(idx, statement))
                continue

            if kind == "MOVE":
                target = (statement.target or "").strip()
                if is_output_mapping(target) or target.upper().startswith("OUTPUTROOT."):
                    mapping_buffer.append((idx, statement))
                else:
                    flush_mapping()
                    add_operation(self._classify_move(idx, statement))
                continue

            if kind in CREATE_TREE_KINDS:
                mapping_buffer.append((idx, statement))
                continue

            if kind == "RETURN":
                expression = (statement.expression or statement.text or "").strip().upper().rstrip(";")
                if expression == "TRUE":
                    continue
                flush_mapping()
                add_operation(self._classify_return(idx, statement))
                continue

            if kind in {"SIGNAL", "RESIGNAL"}:
                flush_mapping()
                add_operation(self._classify_signal(idx, statement))
                continue

            if kind in {"LEAVE", "ITERATE"}:
                mapping_buffer.append((idx, statement))
                continue

            if kind == "SET":
                target = (statement.target or "").strip()
                expression = (statement.expression or "").strip()
                if self._is_java_call(statement):
                    flush_mapping()
                    add_operation(self._classify_java(idx, statement))
                    continue
                if self._is_transport_call(statement):
                    flush_mapping()
                    add_operation(self._classify_transport(idx, statement))
                    continue
                if is_environment_assignment(target):
                    flush_mapping()
                    if is_passthru_expression(expression):
                        db_op, set_op = self._classify_env_passthru(idx, statement, target, expression)
                        add_operation(db_op)
                        add_operation(set_op)
                    else:
                        add_operation(self._classify_env_set(idx, statement, target, expression))
                    continue
                if is_output_mapping(target):
                    if is_passthru_expression(expression):
                        flush_mapping()
                        db_op, set_op = self._classify_output_passthru(idx, statement, target, expression)
                        add_operation(db_op)
                        if set_op:
                            add_operation(set_op)
                    else:
                        mapping_buffer.append((idx, statement))
                    continue
                flush_mapping()
                if expression:
                    add_operation(self._classify_generic_set(idx, statement, target, expression))
                continue

            if kind in {"PASSTHRU", "SELECT", "INSERT", "UPDATE", "DELETE"}:
                flush_mapping()
                add_operation(self._classify_db_statement(idx, statement))
                continue

            if kind == "CALL":
                expression = (statement.expression or statement.text or "").strip()
                if self._is_java_call(statement):
                    flush_mapping()
                    add_operation(self._classify_java(idx, statement))
                    continue
                if is_esql_procedure_call(expression):
                    flush_mapping()
                    add_operation(self._classify_procedure_call(idx, statement))
                    continue
                flush_mapping()
                add_operation(self._classify_db_statement(idx, statement))
                continue

            if kind == "THROW":
                flush_mapping()
                if pending_error_if is not None:
                    add_operation(self._classify_choice_throw(pending_error_if[0], pending_error_if[1]))
                    pending_error_if = None
                else:
                    parent_if = self._find_preceding_if(resolved.statements, idx, skip_indices)
                    if parent_if:
                        add_operation(self._classify_split_if_throw(parent_if[0], parent_if[1], statement))
                    else:
                        add_operation(self._classify_throw(idx, statement))
                continue

            if kind == "IF" and is_error_routing_if(statement):
                flush_mapping()
                add_operation(self._classify_choice_throw(idx, statement))
                pending_error_if = None
                continue

            if kind == "IF":
                if "THROW" in (statement.text or "").upper():
                    flush_mapping()
                    pending_error_if = (idx, statement)
                elif self._is_routing_if(statement):
                    flush_mapping()
                    add_operation(self._classify_routing_if(idx, statement))
                else:
                    mapping_buffer.append((idx, statement))
                continue

            if kind == "TRACE":
                flush_mapping()
                add_operation(self._classify_trace(idx, statement))
                continue

            if self._is_java_call(statement):
                flush_mapping()
                add_operation(self._classify_java(idx, statement))
                continue

            if self._is_transport_call(statement):
                flush_mapping()
                add_operation(self._classify_transport(idx, statement))
                continue

            if kind in {"CASE", "WHILE", "LOOP", "FOR"}:
                mapping_buffer.append((idx, statement))

        flush_mapping()
        return operations

    def _classify_mapping_statements(self, statements: list[ESQLStatement]) -> list[str]:
        classes: set[str] = {ComputeClassification.MAPPING.value}
        for stmt in statements:
            if (stmt.kind or "").upper() == "IF":
                classes.add(ComputeClassification.ROUTING.value)
        return sorted(classes)

    def _classify_declare(
        self, idx: int, statement: ESQLStatement, variable: tuple[str, str]
    ) -> ComputeSemanticOperation:
        return ComputeSemanticOperation(
            operation_id="",
            order=0,
            processor_type=ProcessorType.SET_VARIABLE.value,
            statement_kind="DECLARE",
            source_index=idx,
            source_text=statement.text or "",
            target=variable[0],
            expression=variable[1],
            classifications=[ComputeClassification.VARIABLES.value],
            confidence=0.98,
            reason="DECLARE with InputRoot or literal maps to set-variable",
            evidence=f"statement[{idx}] DECLARE {variable[0]}",
            metadata={"variable_name": variable[0], "value_expression": variable[1]},
        )

    def _classify_env_set(
        self, idx: int, statement: ESQLStatement, target: str, expression: str
    ) -> ComputeSemanticOperation:
        var_name = environment_variable_name(target)
        value = self._dw.payload_expression(expression)
        return ComputeSemanticOperation(
            operation_id="",
            order=0,
            processor_type=ProcessorType.SET_VARIABLE.value,
            statement_kind="SET",
            source_index=idx,
            source_text=statement.text or "",
            target=target,
            expression=expression,
            classifications=[ComputeClassification.VARIABLES.value],
            confidence=0.97,
            reason="SET Environment.* maps to set-variable",
            evidence=f"statement[{idx}] SET {target}",
            metadata={"variable_name": var_name, "value_expression": value},
        )

    def _classify_generic_set(
        self, idx: int, statement: ESQLStatement, target: str, expression: str
    ) -> ComputeSemanticOperation:
        var_name = self._dw._field_name(target.rsplit(".", 1)[-1])
        value = self._dw.payload_expression(expression)
        return ComputeSemanticOperation(
            operation_id="",
            order=0,
            processor_type=ProcessorType.SET_VARIABLE.value,
            statement_kind="SET",
            source_index=idx,
            source_text=statement.text or "",
            target=target,
            expression=expression,
            classifications=[ComputeClassification.VARIABLES.value],
            confidence=0.85,
            reason="Non-OutputRoot SET treated as variable assignment",
            evidence=f"statement[{idx}] SET {target}",
            metadata={"variable_name": var_name, "value_expression": value},
        )

    def _classify_env_passthru(
        self, idx: int, statement: ESQLStatement, target: str, expression: str
    ) -> tuple[ComputeSemanticOperation, ComputeSemanticOperation]:
        db_op = self._classify_passthru(idx, statement, expression, target)
        var_name = environment_variable_name(target)
        sql_op = db_op.metadata.get("sql_operation", "select")
        result_expr = select_result_expression(db_op.metadata.get("sql", "")) if sql_op == "select" else "payload"
        set_op = ComputeSemanticOperation(
            operation_id="",
            order=0,
            processor_type=ProcessorType.SET_VARIABLE.value,
            statement_kind="SET",
            source_index=idx,
            source_text=statement.text or "",
            target=target,
            expression=expression,
            classifications=[ComputeClassification.VARIABLES.value],
            confidence=0.96,
            reason="PASSTHRU result stored in Environment variable",
            evidence=f"statement[{idx}] SET {target} = PASSTHRU(...)",
            metadata={"variable_name": var_name, "value_expression": result_expr},
        )
        return db_op, set_op

    def _classify_output_passthru(
        self, idx: int, statement: ESQLStatement, target: str, expression: str
    ) -> tuple[ComputeSemanticOperation, ComputeSemanticOperation | None]:
        db_op = self._classify_passthru(idx, statement, expression, target)
        return db_op, None

    def _classify_passthru(
        self, idx: int, statement: ESQLStatement, expression: str, target: str = ""
    ) -> ComputeSemanticOperation:
        parsed = parse_passthru(expression)
        if not parsed:
            return ComputeSemanticOperation(
                operation_id="",
                order=0,
                processor_type=ProcessorType.TRANSFORM.value,
                statement_kind="PASSTHRU",
                source_index=idx,
                source_text=statement.text or expression,
                target=target,
                expression=expression,
                classifications=[ComputeClassification.DATABASE.value],
                confidence=0.4,
                reason="PASSTHRU detected but SQL could not be parsed",
                evidence=f"statement[{idx}] {expression[:80]}",
                metadata={"unparsed": True},
            )
        sql, params = parsed
        sql_operation, sql_text = classify_sql(sql)
        processor = {
            "select": ProcessorType.DB_SELECT.value,
            "insert": ProcessorType.DB_INSERT.value,
            "update": ProcessorType.DB_UPDATE.value,
            "stored-procedure": ProcessorType.DB_STORED_PROCEDURE.value,
        }.get(sql_operation, ProcessorType.DB_SELECT.value)
        return ComputeSemanticOperation(
            operation_id="",
            order=0,
            processor_type=processor,
            statement_kind="PASSTHRU",
            source_index=idx,
            source_text=statement.text or expression,
            target=target,
            expression=expression,
            classifications=[ComputeClassification.DATABASE.value],
            confidence=0.97,
            reason="PASSTHRU maps to database connector operation",
            evidence=f"statement[{idx}] PASSTHRU('{sql[:60]}')",
            metadata={"sql": sql_text, "sql_operation": sql_operation, "params": params},
        )

    def _classify_db_statement(self, idx: int, statement: ESQLStatement) -> ComputeSemanticOperation:
        expression = (statement.expression or statement.text or "").strip()
        kind = (statement.kind or "").upper()
        if kind == "PASSTHRU" or is_passthru_expression(expression):
            return self._classify_passthru(idx, statement, expression)
        operation = {
            "SELECT": "select",
            "INSERT": "insert",
            "UPDATE": "update",
            "DELETE": "update",
            "CALL": "stored-procedure",
        }.get(kind, "select")
        processor = {
            "select": ProcessorType.DB_SELECT.value,
            "insert": ProcessorType.DB_INSERT.value,
            "update": ProcessorType.DB_UPDATE.value,
            "stored-procedure": ProcessorType.DB_STORED_PROCEDURE.value,
        }.get(operation, ProcessorType.DB_SELECT.value)
        sql_text = re.sub(r"^(SELECT|INSERT|UPDATE|DELETE|CALL)\s+", "", expression, flags=re.IGNORECASE).strip()
        return ComputeSemanticOperation(
            operation_id="",
            order=0,
            processor_type=processor,
            statement_kind=kind,
            source_index=idx,
            source_text=statement.text or expression,
            expression=expression,
            classifications=[ComputeClassification.DATABASE.value],
            confidence=0.95,
            reason=f"{kind} statement maps to db:{operation}",
            evidence=f"statement[{idx}] {kind}",
            metadata={"sql": sql_text, "sql_operation": operation, "params": []},
        )

    def _classify_throw(self, idx: int, statement: ESQLStatement) -> ComputeSemanticOperation:
        expression = (statement.expression or statement.text or "").strip()
        return ComputeSemanticOperation(
            operation_id="",
            order=0,
            processor_type=ProcessorType.RAISE_ERROR.value,
            statement_kind="THROW",
            source_index=idx,
            source_text=statement.text or expression,
            expression=expression,
            classifications=[ComputeClassification.EXCEPTION.value],
            confidence=0.98,
            reason="THROW maps to raise-error",
            evidence=f"statement[{idx}] THROW",
            metadata={"message": extract_throw_message(expression)},
        )

    def _raw_if_condition(self, text: str) -> str:
        condition = re.sub(r"^IF\s+", "", text.strip(), flags=re.IGNORECASE)
        return re.sub(r"\s+THEN;?$", "", condition, flags=re.IGNORECASE).strip()

    def _find_preceding_if(
        self, statements: list[ESQLStatement], idx: int, skip_indices: set[int]
    ) -> tuple[int, ESQLStatement] | None:
        for prev_idx in range(idx - 1, -1, -1):
            if prev_idx in skip_indices:
                continue
            prev = statements[prev_idx]
            if (prev.kind or "").upper() == "IF":
                return prev_idx, prev
            text = prev.text or ""
            match = re.search(r"IF\s+(.+?)\s+THEN", text, re.IGNORECASE | re.DOTALL)
            if match:
                synthetic = ESQLStatement(
                    statement_type="IF",
                    kind="IF",
                    text=match.group(0),
                    condition=match.group(1).strip(),
                )
                return prev_idx, synthetic
        return None

    def _classify_split_if_throw(
        self, idx: int, if_statement: ESQLStatement, throw_statement: ESQLStatement | None
    ) -> ComputeSemanticOperation:
        if throw_statement and (throw_statement.kind or "").upper() == "THROW":
            synthetic = ESQLStatement(
                statement_type="IF",
                kind="IF",
                text=if_statement.text or "",
                condition=if_statement.condition,
                children=[
                    ESQLStatement(
                        statement_type="THROW",
                        kind="THROW",
                        text=throw_statement.text or "",
                        expression=throw_statement.expression,
                    )
                ],
            )
            return self._classify_choice_throw(idx, synthetic)
        return self._classify_choice_throw(idx, if_statement)

    def _classify_choice_throw(self, idx: int, statement: ESQLStatement) -> ComputeSemanticOperation:
        return ComputeSemanticOperation(
            operation_id="",
            order=0,
            processor_type=ProcessorType.CHOICE.value,
            statement_kind="IF",
            source_index=idx,
            source_text=statement.text or "",
            condition=statement.condition,
            classifications=[ComputeClassification.ROUTING.value, ComputeClassification.EXCEPTION.value],
            confidence=0.96,
            reason="IF ... THROW maps to choice with raise-error branches",
            evidence=f"statement[{idx}] IF with THROW children",
            metadata={"error_routing": True, "statement": statement},
        )

    def _classify_routing_if(self, idx: int, statement: ESQLStatement) -> ComputeSemanticOperation:
        return ComputeSemanticOperation(
            operation_id="",
            order=0,
            processor_type=ProcessorType.CHOICE.value,
            statement_kind="IF",
            source_index=idx,
            source_text=statement.text or "",
            condition=statement.condition,
            classifications=[ComputeClassification.ROUTING.value],
            confidence=0.88,
            reason="IF without OutputRoot mapping classified as routing choice",
            evidence=f"statement[{idx}] IF {statement.condition or ''}",
            metadata={"routing": True, "statement": statement},
        )

    def _classify_propagate(self, idx: int, statement: ESQLStatement) -> ComputeSemanticOperation:
        expression = (statement.expression or statement.text or "").strip()
        terminal_match = re.search(r"TO\s+TERMINAL\s+'([^']+)'", expression, re.IGNORECASE)
        terminal = terminal_match.group(1) if terminal_match else ""
        return ComputeSemanticOperation(
            operation_id="",
            order=0,
            processor_type=ProcessorType.FLOW_REF.value,
            statement_kind="PROPAGATE",
            source_index=idx,
            source_text=statement.text or expression,
            expression=expression,
            classifications=[ComputeClassification.ROUTING.value, ComputeClassification.TRANSPORT.value],
            confidence=0.94,
            reason="PROPAGATE maps to flow continuation / outbound terminal routing",
            evidence=f"statement[{idx}] PROPAGATE",
            metadata={"terminal": terminal, "propagate_expression": expression},
        )

    def _classify_move(self, idx: int, statement: ESQLStatement) -> ComputeSemanticOperation:
        target = (statement.target or "").strip()
        source = (statement.expression or "").strip()
        return ComputeSemanticOperation(
            operation_id="",
            order=0,
            processor_type=ProcessorType.TRANSFORM.value,
            statement_kind="MOVE",
            source_index=idx,
            source_text=statement.text or "",
            target=target,
            expression=source,
            classifications=[ComputeClassification.MAPPING.value],
            confidence=0.9,
            reason="MOVE between message tree references maps to DataWeave field assignment",
            evidence=f"statement[{idx}] MOVE {source} TO {target}",
            metadata={"move_source": source, "move_target": target},
        )

    def _classify_return(self, idx: int, statement: ESQLStatement) -> ComputeSemanticOperation:
        expression = (statement.expression or statement.text or "").strip()
        upper = expression.upper()
        return_false = upper in {"FALSE", "FALSE;"}
        return ComputeSemanticOperation(
            operation_id="",
            order=0,
            processor_type=ProcessorType.FLOW_REF.value if not return_false else ProcessorType.LOGGER.value,
            statement_kind="RETURN",
            source_index=idx,
            source_text=statement.text or expression,
            expression=expression,
            classifications=[ComputeClassification.ROUTING.value],
            confidence=0.95,
            reason="RETURN TRUE continues flow; RETURN FALSE stops propagation",
            evidence=f"statement[{idx}] RETURN {expression}",
            metadata={"return_value": expression, "continue_flow": not return_false},
        )

    def _classify_signal(self, idx: int, statement: ESQLStatement) -> ComputeSemanticOperation:
        expression = (statement.expression or statement.text or "").strip()
        kind = (statement.kind or statement.statement_type or "SIGNAL").upper()
        return ComputeSemanticOperation(
            operation_id="",
            order=0,
            processor_type=ProcessorType.RAISE_ERROR.value,
            statement_kind=kind,
            source_index=idx,
            source_text=statement.text or expression,
            expression=expression,
            classifications=[ComputeClassification.EXCEPTION.value],
            confidence=0.85 if kind == "SIGNAL" else 0.8,
            reason=f"{kind} maps to raise-error / error handler propagation",
            evidence=f"statement[{idx}] {kind}",
            metadata={"signal_expression": expression, "resignal": kind == "RESIGNAL"},
        )

    def _classify_procedure_call(self, idx: int, statement: ESQLStatement) -> ComputeSemanticOperation:
        expression = (statement.expression or statement.text or "").strip()
        match = re.match(r"CALL\s+([A-Za-z_][\w.]*)\s*\(", expression, re.IGNORECASE)
        callee = match.group(1) if match else expression
        return ComputeSemanticOperation(
            operation_id="",
            order=0,
            processor_type=ProcessorType.SUBFLOW_CALL.value,
            statement_kind="CALL",
            source_index=idx,
            source_text=statement.text or expression,
            expression=expression,
            classifications=[ComputeClassification.ROUTING.value],
            confidence=0.88,
            reason="ESQL module procedure CALL maps to subflow / helper invocation",
            evidence=f"statement[{idx}] CALL {callee}",
            metadata={"callee": callee, "procedure_call": True},
        )

    def _classify_trace(self, idx: int, statement: ESQLStatement) -> ComputeSemanticOperation:
        text = (statement.text or statement.expression or "").strip()
        return ComputeSemanticOperation(
            operation_id="",
            order=0,
            processor_type=ProcessorType.LOGGER.value,
            statement_kind="TRACE",
            source_index=idx,
            source_text=text,
            classifications=[ComputeClassification.LOGGING.value],
            confidence=0.92,
            reason="TRACE maps to logger",
            evidence=f"statement[{idx}] {text[:60]}",
            metadata={"message": text},
        )

    def _classify_java(self, idx: int, statement: ESQLStatement) -> ComputeSemanticOperation:
        expression = (statement.expression or statement.text or "").strip()
        return ComputeSemanticOperation(
            operation_id="",
            order=0,
            processor_type=ProcessorType.JAVA_INVOKE.value,
            statement_kind=(statement.kind or "CALL").upper(),
            source_index=idx,
            source_text=statement.text or expression,
            expression=expression,
            classifications=[ComputeClassification.JAVA.value],
            confidence=0.9,
            reason="Java package or CALL pattern detected",
            evidence=f"statement[{idx}] {expression[:80]}",
            metadata={"java_reference": expression},
        )

    def _classify_transport(self, idx: int, statement: ESQLStatement) -> ComputeSemanticOperation:
        expression = (statement.expression or statement.text or "").strip()
        upper = expression.upper()
        processor = ProcessorType.MQ_PUBLISH.value if "MQ" in upper or "JMS" in upper else ProcessorType.HTTP_REQUEST.value
        return ComputeSemanticOperation(
            operation_id="",
            order=0,
            processor_type=processor,
            statement_kind=(statement.kind or "SET").upper(),
            source_index=idx,
            source_text=statement.text or expression,
            expression=expression,
            classifications=[ComputeClassification.TRANSPORT.value],
            confidence=0.85,
            reason="Destination.MQ/HTTP or transport API detected",
            evidence=f"statement[{idx}] {expression[:80]}",
            metadata={"transport_expression": expression},
        )

    def _is_routing_if(self, statement: ESQLStatement) -> bool:
        if not statement.children:
            return bool(statement.condition)
        for child in statement.children:
            if child.kind in {"SET"} and is_output_mapping(child.target or ""):
                return False
        return True

    def _is_java_call(self, statement: ESQLStatement) -> bool:
        text = (statement.expression or statement.text or "").strip()
        if is_esql_procedure_call(text):
            return False
        if re.search(r"\bjava\s*:\s*[\w.]+", text, re.IGNORECASE):
            return True
        if re.search(r"\bcom\.[a-z][\w.]*\s*\(", text, re.IGNORECASE):
            return True
        kind = (statement.kind or "").upper()
        if kind == "CALL" and "PASSTHRU" not in text.upper():
            if re.search(r"\bcom\.[a-z][\w.]*\s*\(", text, re.IGNORECASE):
                return True
        return False

    def _is_transport_call(self, statement: ESQLStatement) -> bool:
        text = (statement.expression or statement.text or "").upper()
        return any(
            marker in text
            for marker in (
                "DESTINATION.MQ",
                "DESTINATION.HTTP",
                "DESTINATION.REST",
                "MQPUT",
                "MQGET",
                "HTTPREQUEST",
            )
        )

    def _declare_variable(self, statement: ESQLStatement) -> tuple[str, str] | None:
        name = (statement.target or "").strip()
        expression = (statement.expression or "").strip()
        if not name:
            return None
        input_path = re.search(r"(InputRoot\.[\w.]+)", expression, re.IGNORECASE)
        if input_path:
            return name, self._dw.payload_expression(input_path.group(1))
        initial = self._dw._declare_initial_value(expression)
        if initial:
            return name, self._dw._expression_to_dw(initial)
        return None


def attach_compute_graph(node: Node, project: MigrationProject) -> ComputeOperationGraph:
    """Classify a Compute node and attach graph to IR (backward-compatible)."""
    engine = ComputeDecisionEngine()
    graph = engine.classify(node, project)
    node.compute_graph = graph
    node.compute_operations = graph.operations
    configuration = dict(node.configuration or {})
    configuration["computeClassifications"] = graph.classifications
    configuration["computeMixedLogic"] = graph.mixed_logic
    configuration["computeConfidence"] = graph.confidence
    configuration["computeOperationCount"] = len(graph.operations)
    node.configuration = configuration
    return graph


def is_environment_assignment(target: str) -> bool:
    upper = target.upper()
    return upper.startswith("ENVIRONMENT.") or upper.startswith("LOCALENVIRONMENT.")


def is_output_mapping(target: str) -> bool:
    upper = target.upper()
    return upper.startswith("OUTPUTROOT.")


def is_passthru_expression(expression: str) -> bool:
    return bool(expression) and expression.strip().upper().startswith("PASSTHRU")


def is_esql_procedure_call(expression: str) -> bool:
    text = expression.strip()
    if not text.upper().startswith("CALL "):
        return False
    if is_passthru_expression(text):
        return False
    if re.search(r"\b(SELECT|INSERT|UPDATE|DELETE)\b", text, re.IGNORECASE):
        return False
    match = re.match(r"^CALL\s+([A-Za-z_][\w.]*)\s*\(([^)]*)\)\s*;?$", text, re.IGNORECASE)
    if not match:
        return False
    callee = match.group(1)
    args = match.group(2).strip()
    if "?" in args:
        return False
    if "." in callee and callee.split(".", 1)[0].islower():
        return False
    return True


def is_output_move(statement: ESQLStatement) -> bool:
    target = (statement.target or "").strip()
    return target.upper().startswith("OUTPUTROOT.")


def environment_variable_name(target: str) -> str:
    parts = target.split(".")
    return parts[-1]


def parse_passthru(expression: str) -> tuple[str, list[str]] | None:
    match = re.match(r"PASSTHRU\s*\(\s*'([^']*)'(?:\s*,\s*(.+))?\)\s*;?$", expression.strip(), re.IGNORECASE)
    if not match:
        match = re.match(r'PASSTHRU\s*\(\s*"([^"]*)"(?:\s*,\s*(.+))?\)\s*;?$', expression.strip(), re.IGNORECASE)
    if not match:
        return None
    sql = match.group(1).strip()
    args_raw = (match.group(2) or "").strip()
    params = [part.strip() for part in split_sql_args(args_raw) if part.strip()] if args_raw else []
    return sql, params


def split_sql_args(raw: str) -> list[str]:
    args: list[str] = []
    current: list[str] = []
    depth = 0
    quote: str | None = None
    for char in raw:
        if char in {"'", '"'}:
            quote = None if quote == char else char if quote is None else quote
        if char == "(" and quote is None:
            depth += 1
        if char == ")" and quote is None and depth > 0:
            depth -= 1
        if char == "," and depth == 0 and quote is None:
            args.append("".join(current).strip())
            current = []
            continue
        current.append(char)
    if current:
        args.append("".join(current).strip())
    return args


def classify_sql(sql: str) -> tuple[str, str]:
    upper = sql.strip().upper()
    if upper.startswith("INSERT"):
        return "insert", sql
    if upper.startswith("UPDATE"):
        return "update", sql
    if upper.startswith("DELETE"):
        return "update", sql
    if upper.startswith("CALL"):
        return "stored-procedure", sql
    return "select", sql


def parameterize_sql(sql: str, params: list[str]) -> tuple[str, dict[str, str]]:
    param_map: dict[str, str] = {}
    index = 0

    def replace_placeholder(match: re.Match[str]) -> str:
        nonlocal index
        if index < len(params):
            name = re.sub(r"[^A-Za-z0-9_]", "_", params[index])
            if not name or name[0].isdigit():
                name = f"param{index}"
            index += 1
        else:
            name = f"param{index}"
            index += 1
        param_map[name] = f"vars.{name}" if name.isidentifier() else f"vars.{name}"
        return f":{name}"

    converted = re.sub(r"\?", replace_placeholder, sql)
    for position, param in enumerate(params):
        name = re.sub(r"[^A-Za-z0-9_]", "_", param)
        if not name or name[0].isdigit():
            name = f"param{position}"
        if name not in param_map:
            param_map[name] = DataWeaveGenerator().payload_expression(param)
    return converted, param_map


def select_result_expression(sql: str) -> str:
    column_match = re.search(r"SELECT\s+(?:DISTINCT\s+)?(\w+)", sql, re.IGNORECASE)
    if column_match:
        column = column_match.group(1)
        if column.upper() != "FROM":
            return f"payload[0].{column}"
    return "payload[0]"


def extract_throw_message(expression: str) -> str:
    values_match = re.search(r"VALUES\s*\(\s*'([^']*)'", expression, re.IGNORECASE)
    if values_match:
        return values_match.group(1)
    quoted = re.search(r"'([^']*)'", expression)
    if quoted:
        return quoted.group(1)
    return expression[:120]


def is_error_routing_if(statement: ESQLStatement) -> bool:
    if (statement.kind or "").upper() != "IF":
        return False
    if "THROW" in (statement.text or "").upper():
        return True
    for child in statement.children or []:
        if child.kind in {"IF", "ELSEIF", "ELSE"}:
            for nested in child.children or []:
                if nested.kind == "THROW":
                    return True
        if child.kind == "THROW":
            return True
    return False
