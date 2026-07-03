# IBM App Connect / ACE to MuleSoft 4 Conversion Guide

## Overview

This guide explains how to build a production-grade migration tool for IBM App Connect Enterprise (ACE) or IBM Integration Bus (IIB) to MuleSoft 4. It covers message flow traversal, disconnected and cross-flow linkage, palette-to-Mule mappings, Compute/ESQL conversion, Java conversion strategy, database operation mapping, DataWeave generation, and recommended use of deterministic rules vs. LLM-assisted translation. The sample `.msgflow` files show that IBM flows are serialized as XMI graphs with explicit `nodes` and `connections`, and that routing behavior depends on source and target terminals such as `OutTerminal.out`, `OutTerminal.out1`, `OutTerminal.out2`, `OutTerminal.out3`, and `OutTerminal.catch`.[cite:1]

The sample also shows a realistic orchestration case: one main flow receives a retail request from an MQ input queue, invokes a Compute node, fans out to three MQ output queues, separately receives three response queues, and routes all three responses to a final MQ output queue, while a catch path routes unknown orders to a separate queue.[cite:1] The smaller attached flows follow the common linear pattern `MQInput -> Compute -> MQOutput`, which is the most common baseline pattern for deterministic migration.[cite:2][cite:3][cite:4]

## Graph model

Each `.msgflow` should be converted into an internal graph model with four core entities: flow metadata, nodes, edges, and terminal semantics. In the attached files, each node has a unique `xmiid`, a palette type such as `ComIbmMQInput.msgnode`, `ComIbmCompute.msgnode`, `ComIbmMQOutput.msgnode`, or `ComIbmThrow.msgnode`, and node-specific properties such as queue names or `computeExpression` references.[cite:1][cite:2][cite:3][cite:4]

Edges should preserve both the source and target node IDs and the terminal names. This is essential because IBM ACE semantics are terminal-driven, not just node-driven; for example, the main flow uses one Compute node whose outgoing terminals `out`, `out1`, `out2`, and `out3` represent different branches, while `catch` on the source node leads to a different business outcome.[cite:1]

A robust internal model should include these fields:

- `flowId`, `flowName`, `sourceFile`
- `nodeId`, `nodeType`, `label`, `properties`
- `sourceNodeId`, `sourceTerminal`, `targetNodeId`, `targetTerminal`
- `incomingEdges[]`, `outgoingEdges[]`
- `queueName`, `messageDomain`, `messageSet`, `esqlRoutineRef`
- `monitorEvents[]`

## Traversal strategy

Breadth-first search (BFS) is the best primary traversal for message-flow-to-Mule conversion because Mule flows are easier to generate when sibling branches are discovered together rather than one branch being completed to full depth before the others. The attached main flow demonstrates why: a single Compute node fans out to three independent MQ output branches, and BFS preserves that branching context immediately, which helps detect `<scatter-gather>` or route-group patterns early.[cite:1]

Depth-first search (DFS) is still useful, but for a different pass. DFS should be used for dependency analysis, cycle detection, cross-flow dependency ordering, and subflow reference resolution; BFS should be used for flow serialization and route grouping.[cite:1][cite:4]

### Recommended traversal passes

| Pass | Algorithm | Purpose |
|---|---|---|
| Parse pass | None | Build node and edge registry from XMI |
| Flow serialization pass | BFS | Generate Mule XML in branch-aware order |
| Dependency pass | DFS | Detect subflow ordering and cycles |
| Connectivity audit | BFS/DFS | Find unvisited and disconnected components |
| Cross-flow linkage | Graph matching | Connect MQOutput queue producers to MQInput consumers |

## Visited and unvisited nodes

Maintain `visited`, `unvisited`, `entryNodes`, and `disconnectedComponents` for every flow. In practical terms, after starting BFS from each true entry node, any remaining nodes that are still unvisited are either disconnected graph components or separate entry-point flows that should be emitted as separate Mule flows.[cite:1]

This matters in the sample because `Main_Process_Order_Flow.msgflow` contains multiple MQ input nodes that are not graph-connected from the first source node; they represent additional inbound queue listeners, not graphical errors. Specifically, the file includes one initial MQ input and later three other MQ input nodes for response queues, all eventually routed to the final response publisher.[cite:1]

### Recommended rules

- Entry node = node with zero incoming graphical edges.
- If the entry node type is an input palette such as MQInput, HTTPInput, SOAPInput, or FileInput, emit a Mule `<flow>`.
- If an unvisited component starts with another input node, emit a second Mule `<flow>`.
- If an unvisited component has no valid source node, flag it as orphaned and generate a migration warning report.
- If an already visited node is encountered again through another edge, treat it as a merge/join candidate, not as a second conversion target.

## Cross-flow linkage

IBM implementations often split business processing across multiple `.msgflow` files and link them through MQ queues rather than graphical connections. The attached files clearly show this queue-driven chaining. The main flow publishes to `BTMRETAILORDERITEMINQ`, and `Order_Item_Request_Flow.msgflow` consumes from the same queue.[cite:1][cite:4] That request flow then publishes to `BTMRETAILORDERITEMDESPATCHINQ`, and `Order_Item_Despatch_Flow.msgflow` consumes from that queue.[cite:2][cite:4] The despatch flow then writes to `BTMRETAILORDERITEMDESPATCHOUTQ`, which is consumed by `Order_Item_Response_Flow.msgflow`.[cite:2][cite:3]

This means your migration tool must construct both an **intra-flow graph** and a **cross-flow transport graph**. Queue names, topic names, HTTP endpoints, file paths, and subflow references should all become linking keys in a project-wide registry.[cite:1][cite:2][cite:3][cite:4]

### Queue registry model

| Key | Producer example | Consumer example | Use |
|---|---|---|---|
| MQ queue name | `BTMRETAILORDERITEMINQ` from main flow.[cite:1] | `BTMRETAILORDERITEMINQ` in order item request flow.[cite:4] | Infer flow chain |
| MQ queue name | `BTMRETAILORDERITEMDESPATCHINQ` from request flow.[cite:4] | `BTMRETAILORDERITEMDESPATCHINQ` in despatch flow.[cite:2] | Infer downstream listener |
| MQ queue name | `BTMRETAILORDERITEMDESPATCHOUTQ` from despatch flow.[cite:2] | `BTMRETAILORDERITEMDESPATCHOUTQ` in response flow.[cite:3] | Infer response step |

## IBM palette to Mule mapping

The sample files expose four IBM palette families directly: MQInput, MQOutput, Compute, and Throw.[cite:1][cite:2][cite:3][cite:4] A complete conversion tool should support far more than those four, but the same rule applies: convert each palette type using a deterministic mapping table first, then attach transformation or error logic.

### Core mapping table

| IBM ACE / IIB palette | Typical meaning | MuleSoft 4 target | Notes |
|---|---|---|---|
| MQInput | Inbound listener from IBM MQ queue | `jms:listener` or IBM MQ connector listener | Queue becomes listener destination |
| MQOutput | Outbound publish/send to queue | `jms:publish` | Queue becomes destination |
| Compute | ESQL/Java transformation, routing, enrichment | `ee:transform`, `choice`, `set-variable`, connector ops, or Java module | Depends on body of logic |
| Throw | Raise exception / failure path | `raise-error` | Map error type and description |
| Filter | Route by condition | `choice` | One when clause per predicate |
| RouteToLabel / Label | Jump label routing | `choice`, `flow-ref`, or subflow rewrite | Needs normalization |
| Database / JDBC nodes | SQL select/insert/update/procedure | `db:*` operations | Translate SQL and params |
| HTTPInput | HTTP endpoint source | `http:listener` | Path + method inference |
| HTTPRequest | Outbound HTTP call | `http:request` | Map headers, query params, body |
| SOAPInput / SOAPRequest | SOAP service/provider or consumer | Web Service Consumer / APIKit SOAP pattern | Often needs WSDL-driven config |
| FileInput / FileOutput | File polling and writing | `file:listener`, `file:write` | Preserve move/archive policy |
| JavaCompute | Java custom processing | Java module / custom Mule SDK / helper class | Deterministic shell + code migration |
| Trace / Log | Diagnostics | `logger` | Map format and level |
| Collector / Aggregate | Multi-message aggregation | `scatter-gather` + aggregation or object store strategy | Pattern detection required |
| Timeout / Delay | Wait or timeout branch | Scheduler / Until Successful / reconnection or async strategy | Semantic mapping required |

### MQInput conversion pattern

The MQ input nodes in all four sample flows expose queue name, message domain, and optional message set metadata.[cite:1][cite:2][cite:3][cite:4] In Mule, this normally becomes a listener configuration plus optional transformation of the inbound payload to the right MIME type.

Example pattern:

```xml
<flow name="order-item-request-flow">
  <jms:listener config-ref="IBM_MQ_Config" destination="BTMRETAILORDERITEMINQ"/>
  <!-- optional transform if XMLNSC -->
</flow>
```

### MQOutput conversion pattern

MQ output nodes should become a publish/send step. The sample flows use MQ output nodes for normal business transport and final business response publication.[cite:1][cite:2][cite:3][cite:4]

```xml
<jms:publish config-ref="IBM_MQ_Config" destination="BTMRETAILORDERITEMDESPATCHOUTQ"/>
```

### Throw conversion pattern

The main flow contains a Throw node and a branch connected from the Compute node through terminal `out3` to that Throw node.[cite:1] This should normally become a `raise-error` or an explicitly modeled failure branch in Mule.

```xml
<raise-error type="MIGRATION:BUSINESS_ERROR" description="Converted from IBM Throw node"/>
```

## Fan-out, joins, and repetitive patterns

The most important structural pattern in the sample is the fan-out Compute in the main flow, where one Compute node sends messages to three MQ output queues using terminals `out`, `out1`, and `out2`, while a fourth terminal leads to Throw.[cite:1] This should trigger a structural pattern detector rather than naive linear serialization.

### Pattern rules

- If a node has multiple non-catch outgoing edges to business targets, detect a fan-out pattern.
- If all branches are independent and logically concurrent, generate `<scatter-gather>`.
- If only one branch should be chosen based on conditions encoded in ESQL, generate `<choice>` instead.
- If multiple downstream response listeners later republish into one shared response flow, model that as separate inbound Mule flows unless the migration architecture intentionally consolidates them.

### Repetitive palette chains

The smaller flows all use `MQInput -> Compute -> MQOutput`.[cite:2][cite:3][cite:4] This repetitive graph shape is a good basis for template extraction. Your tool should fingerprint graph motifs and emit reusable conversion templates, for example:

- Inbound transport template
- Transform-and-publish template
- Error routing template
- Request-response over MQ template

A graph signature can be built from node types, edge count, terminal count, and normalized property classes. This lets the tool cluster similar flows and reduce conversion effort.

## Compute node conversion strategy

Compute nodes are the hardest part of the migration because they may contain pure mapping logic, routing logic, variable manipulation, exception logic, SQL execution, environment access, or embedded Java calls. The sample files identify Compute logic through `computeExpression` values like `esql:routine:MainProcessOrderFlowProcessOrder.Main`, `esql:routine:OrderItemDespatchFlowCompute.Main`, `esql:routine:OrderItemRequestFlowCompute.Main`, and `esql:routine:OrderItemResponseFlowCompute.Main`.[cite:1][cite:2][cite:3][cite:4]

A good converter should classify every Compute node into one or more of these subtypes before generating Mule code:

| Compute subtype | Typical IBM sign | Mule target |
|---|---|---|
| Pure payload mapping | `SET OutputRoot... = ...` | `ee:transform` with DataWeave |
| Conditional routing | `IF/ELSE`, `CASE`, route labels | `choice` or DW condition + `flow-ref` |
| Variable assignment | `SET Environment.*`, `SET LocalEnvironment.*` | `set-variable`, `vars.*`, attributes |
| SQL execution | `PASSTHRU`, `Database.{...}`, stored proc calls | `db:select`, `db:insert`, `db:update`, `db:stored-procedure` |
| Java invocation | External Java call or JavaCompute | Java module / helper class / custom connector |
| Exception creation | `THROW USER EXCEPTION` | `raise-error` or error handler branch |
| Header/property manipulation | MQRFH2 / LocalEnvironment / Destination | `attributes`, `vars`, connector-specific metadata |

### Compute conversion decision tree

1. Parse ESQL routine body.
2. Detect all `SET OutputRoot` assignments.
3. Detect `IF/ELSEIF/CASE` routing logic.
4. Detect `Environment`, `LocalEnvironment`, and `InputLocalEnvironment` usage.
5. Detect SQL, PASSTHRU, database procedures, or ODBC/JDBC calls.
6. Detect Java package or class usage.
7. Detect exception paths.
8. Split one IBM Compute into multiple Mule steps when necessary.

A common mistake is trying to force every Compute node into one DataWeave script. That only works for pure mapping. Routing, DB access, and Java invocation should be broken into separate Mule processors for maintainability.

### Enterprise Compute Decision Engine

A production-grade converter must treat each Compute node as a **semantic decomposition problem**, not as a single transform target. The engine executes the following deterministic pipeline for every Compute node:

```
Compute Node
    ↓
Read computeExpression
    ↓
Resolve ESQL module
    ↓
Load ESQL source
    ↓
Parse AST
    ↓
Extract semantic operations
    ↓
Classify operations
    ↓
Generate Mule processor sequence
```

**Rule:** One Compute node must **never** automatically become one `<ee:transform>` component. The `computeExpression` reference is only the entry point to the underlying ESQL routine. The routine body may contain many independent semantic operations, each of which maps to a different Mule processor family.

#### One Compute → multiple Mule processors

| ESQL semantic operation | Mule processor target |
|---|---|
| `SET OutputRoot.*` | `ee:transform` (DataWeave mapping only) |
| `SET Environment.*` / `SET LocalEnvironment.*` | `set-variable` |
| `DECLARE` with `InputRoot` reference | `set-variable` |
| `IF` / `ELSEIF` / `CASE` (routing) | `choice` |
| `PASSTHRU('SELECT ...')` | `db:select` |
| `PASSTHRU('INSERT ...')` | `db:insert` |
| `PASSTHRU('UPDATE ...')` / `DELETE` | `db:update` |
| `CALL` procedure / stored proc pattern | `db:stored-procedure` |
| HTTP invocation / `Destination.HTTP` | `http:request` |
| MQ publish / `Destination.MQ` | `ibm-mq:publish` or `jms:publish` |
| Java class or `JavaCompute` call | `java:invoke` / `java:invoke-static` |
| `THROW USER EXCEPTION` | `raise-error` |
| `TRACE` / diagnostic logging | `logger` |

When a single ESQL routine contains operations from multiple rows above, emit **one ordered processor per classified operation** (or per batched mapping group), preserving source statement order.

### Classification algorithm

For every Compute node, run classification **per semantic operation** extracted from the AST—not per node. A single Compute may hold multiple simultaneous classifications.

#### Primary classification dimensions

| Classification | Detection signals | Mule emission |
|---|---|---|
| **Mapping** | `SET OutputRoot.*`, `CREATE FIELD` on output tree, pure value `IF` branches with `SET OutputRoot` only | `ee:transform` + DWL file |
| **Routing** | `IF/ELSEIF/CASE` driving terminal selection, `PROPAGATE TO LABEL`, route labels, fan-out conditions | `choice`, `flow-ref` |
| **Database** | `PASSTHRU`, `SELECT`, `INSERT`, `UPDATE`, `DELETE`, `CALL` proc, `Database.*` references | `db:select`, `db:insert`, `db:update`, `db:stored-procedure` |
| **Java** | Java package imports, `CALL` to external class, `JavaCompute` reference | `java:invoke-static` or helper class |
| **Variables** | `DECLARE`, `SET Environment.Variables.*`, `SET LocalEnvironment.*` | `set-variable` + `vars.*` |
| **Exception** | `THROW`, `DECLARE HANDLER`, exception list manipulation | `raise-error`, `error-handler` scope |
| **Transport** | `Destination.MQ`, `Destination.HTTP`, `Destination.SOAP`, file destination writes | Connector publish/request operations |
| **Mixed Logic** | Two or more primary classifications in the same routine | Split into ordered multi-processor sequence |

#### Classification procedure

1. Resolve `computeExpression` → ESQL module name + routine name (e.g. `ProcessOrderModule.ProcessOrder`).
2. Load the matching `.esql` source from the project-wide artifact registry.
3. Parse the routine body into an AST with statement-level nodes (`SET`, `DECLARE`, `IF`, `PASSTHRU`, `THROW`, `CALL`, `PROPAGATE`, etc.).
4. For each AST statement, extract a **semantic operation** record:
   - `operation_id`, `statement_type`, `source_text`, `target_tree`, `expression`, `dependencies[]`
5. Assign one or more **classification tags** per operation using deterministic rules (table above).
6. If multiple tags apply (e.g. `SET Environment.Variables.x = PASSTHRU(...)` → **Variables** + **Database**), record both and split into two processors.
7. Mark the Compute node as **Mixed Logic** when `len(unique_classifications) > 1`.
8. Preserve statement order when building the final processor sequence.

#### Mixed classification example

```esql
DECLARE customerId CHARACTER InputRoot.XMLNSC.Order.CustId;
SET Environment.Variables.custStatus =
    PASSTHRU('SELECT STATUS FROM CUSTOMERS WHERE ID = ?', customerId);
SET OutputRoot.XMLNSC.Response.Status = TRIM(Environment.Variables.custStatus);
IF Environment.Variables.custStatus = 'BLOCKED' THEN
  THROW USER EXCEPTION VALUES ('Customer is blocked');
END IF;
```

| Operation | Classifications | Processors emitted |
|---|---|---|
| `DECLARE customerId` | Variables | `set-variable` |
| `SET Environment... = PASSTHRU(SELECT...)` | Variables, Database | `db:select` → `set-variable` |
| `SET OutputRoot...Status = TRIM(...)` | Mapping | `ee:transform` |
| `IF ... THROW` | Routing, Exception | `choice` → `raise-error` |

Compute node classification: **Mixed Logic** (Variables + Database + Mapping + Routing + Exception).

### Processor generation pipeline

After classification, convert semantic operations into an ordered Mule processor graph:

```
Input (Compute node + computeExpression)
    ↓
AST (parsed ESQL routine body)
    ↓
Semantic Operations (one record per statement)
    ↓
Operation Graph (ordered, dependency-aware)
    ↓
Ordered Mule Processors (set-variable, db:*, ee:transform, choice, raise-error, ...)
    ↓
Mule XML (flow fragment embedded in msgflow conversion output)
```

#### Operation graph rules

- **Sequential default:** Process operations in source statement order.
- **Batch mapping:** Consecutive `SET OutputRoot.*` statements with no intervening side effects may batch into a single `ee:transform` + one DWL file.
- **Flush before side effect:** Emit any pending mapping batch before `db:*`, `http:request`, `raise-error`, or transport operations.
- **SQL stays SQL:** Never embed executable SQL inside DataWeave. Use `db:input-parameters` for bind variables.
- **Rejoin detection:** If an operation reads a variable set by a prior operation in the same routine, include it in the dependency graph to preserve ordering.

#### Generation output model

Each generated processor entry should carry:

| Field | Purpose |
|---|---|
| `processor_type` | Mule component tag (e.g. `db:select`, `ee:transform`) |
| `source_operation_ids[]` | Traceability back to ESQL AST nodes |
| `classifications[]` | Tags from classification step |
| `confidence` | Score 0.0–1.0 |
| `reason` | Human-readable classification rationale |
| `evidence` | Source text snippet or AST path |
| `mule_fragment` | Generated XML snippet |
| `dwl_files[]` | Associated DataWeave resources (mapping only) |

### Confidence scoring

Every classified operation must include a confidence record before emission. This enables automated QA and manual review prioritization.

#### Score bands

| Score | Meaning | Action |
|---|---|---|
| **0.90 – 1.00** | Deterministic match (exact pattern) | Auto-emit processor |
| **0.70 – 0.89** | Strong match with minor ambiguity | Auto-emit with review flag |
| **0.50 – 0.69** | Partial match, multiple valid targets | Emit best-effort + mandatory review |
| **< 0.50** | Unrecognized or conflicting pattern | Emit skeleton + manual remediation report |

#### Confidence record schema

```json
{
  "operation_id": "stmt_003",
  "classifications": ["Database", "Variables"],
  "confidence": 0.95,
  "reason": "PASSTHRU with SELECT keyword and Environment.Variables assignment target",
  "evidence": "SET Environment.Variables.custStatus = PASSTHRU('SELECT STATUS FROM CUSTOMERS WHERE ID = ?', customerId)"
}
```

#### Scoring rules (deterministic)

- `SET OutputRoot.* = InputRoot.*` (direct field copy) → **0.98** Mapping
- `SET OutputRoot.* = <function>(InputRoot.*)` → **0.95** Mapping
- `PASSTHRU('SELECT ...')` → **0.97** Database
- `PASSTHRU('INSERT|UPDATE|DELETE ...')` → **0.97** Database
- `CALL <identifier>(...)` matching known proc pattern → **0.92** Database
- `SET Environment.Variables.*` without PASSTHRU → **0.96** Variables
- `DECLARE ... InputRoot.*` → **0.96** Variables
- `IF ... THROW` (no OutputRoot SET in branch) → **0.94** Routing + Exception
- `IF ... SET OutputRoot.*` only → **0.93** Mapping (value assignment, not routing)
- Java package reference detected → **0.90** Java
- Unparseable expression or unknown function → **0.40** Mixed Logic (manual review)

### Implementation guidance

1. **Deterministic first:** The entire classification and processor-generation pipeline must run without LLM involvement for all pattern-matched ESQL constructs listed in this guide.
2. **LLM only for ambiguity:** Invoke an LLM only when confidence falls below **0.70**—typically for complex nested expressions, uncommon ESQL functions, or dynamic SQL assembly that cannot be parsed into a safe `db:*` operation.
3. **Never LLM for structure:** Flow skeleton decisions (which processor type to emit) are always rule-driven. LLMs may assist with DataWeave expression translation inside an already-classified Mapping operation, not with choosing processor types.
4. **Validate before emit:** Run DWL syntax validation on mapping outputs and XML schema validation on generated fragments before accepting them into the migration artifact bundle.
5. **Audit trail:** Persist the full classification record (operation graph + confidence scores) in the migration report so reviewers can trace every Mule processor back to its ESQL source statement.
6. **Regression tests:** Maintain a fixture library of real Compute routines (pure mapping, mixed, DB-heavy, routing-heavy) and assert expected processor counts and types for each.

### Accelerator implementation (current)

The `iib-mule-migration` project implements the pipeline above with these modules:

| Module | Responsibility |
|---|---|
| `generators/esql_resolver.py` | Resolves `computeExpression` → ESQL module/routine; `link_compute_nodes()` attaches metadata and invokes classification |
| `generators/compute_classifier.py` | `ComputeDecisionEngine` — parses resolved ESQL statements, extracts semantic operations, assigns classifications, confidence, evidence, and builds an ordered `ComputeOperationGraph` |
| `generators/compute_processor_generator.py` | Renders each `ComputeSemanticOperation` in the graph to Mule XML (`ee:transform`, `set-variable`, `db:*`, `choice`, `raise-error`, `logger`, etc.) and DWL artifacts |
| `generators/mule_xml_generator.py` | Delegates `COMPUTE` nodes to `ComputeProcessorGenerator` during flow XML generation |
| `ir/iib_ir_models.py` | `ComputeSemanticOperation`, `ComputeOperationGraph`, `ComputeClassification`, `ProcessorType`; each `Node` exposes `compute_operations` and `compute_graph` |
| `ir/iib_ir_builder.py` | Calls `link_compute_nodes()` after IR build so Compute nodes carry operation graphs before generation |

**Execution flow:**

```
msgflow / .esql parse
    → IIBIRBuilder.build()
    → link_compute_nodes()  [ESQLResolver + ComputeDecisionEngine]
    → Node.compute_graph populated
    → MuleXMLGenerator / ComputeProcessorGenerator
    → ordered Mule processors + DWL files
```

**IR fields on each Compute node:**

- `compute_graph.operations[]` — ordered list with `operation_id`, `processor_type`, `classifications`, `dependencies`, `confidence`, `reason`, `evidence`, `metadata`
- `compute_graph.mixed_logic` — `true` when multiple classification dimensions appear in one routine
- `configuration.computeClassifications`, `computeMixedLogic`, `computeConfidence`, `computeOperationCount` — backward-compatible summary fields

**Current limitations (manual follow-up may be required):**

- Java invocations and transport calls (`Destination.MQ`, `Destination.HTTP`) are classified and emit review placeholders (`logger` + XML comment) until connector configs are supplied.
- ESQL `IF ... THEN` lines without semicolons may parse as `RAW` statements; the classifier uses look-back heuristics to pair split `IF`/`THROW` pairs.
- `TRACE` statements without a dedicated AST kind are detected from `RAW` text starting with `TRACE`.
- When no ESQL body resolves, a single passthrough `ee:transform` is emitted at confidence `0.50`.

Regression coverage lives in `tests/test_compute_esql_splitting.py` (pure mapping, routing, database, Java, variables, throw, mixed logic, large compute, IR linkage).

## ESQL to DataWeave conversion

All attached flows expose ESQL references through `computeExpression`, but the actual ESQL source files are not attached, so the conversion tool must resolve those references project-wide before generating DataWeave.[cite:1][cite:2][cite:3][cite:4] The ESQL routine inventory should therefore be extracted from all `.msgflow` files first, and only then should the tool scan `.esql` files to find matching module and routine definitions.[cite:1][cite:2][cite:3][cite:4]

### Deterministic ESQL to DWL patterns

| ESQL pattern | DataWeave pattern |
|---|---|
| `SET OutputRoot.XMLNSC.A = InputRoot.XMLNSC.B;` | `A: payload.B` |
| `SET OutputRoot.JSON.Data.x = InputRoot.XMLNSC.y;` | `x: payload.y` |
| `IF a = b THEN ... ELSE ... END IF;` | `if (vars.a == vars.b) ... else ...` |
| `COALESCE(x, y)` | `(x default y)` |
| `TRIM(x)` | `trim(x)` |
| `SUBSTRING(x FROM 1 FOR 3)` | `x[0 to 2]` or string slicing helper |
| `CAST(x AS CHARACTER)` | `x as String` |
| `CAST(x AS INTEGER)` | `x as Number` |
| `CURRENT_DATE` | `now() as Date` or `now()` formatting |
| `CURRENT_TIMESTAMP` | `now()` |

### Example mapping

IBM ESQL style:

```esql
SET OutputRoot.XMLNSC.Order.Id = InputRoot.XMLNSC.Order.OrderId;
SET OutputRoot.XMLNSC.Order.Customer = TRIM(InputRoot.XMLNSC.Order.CustomerName);
```

Mule DataWeave style:

```dw
%dw 2.0
output application/xml
---
Order: {
  Id: payload.Order.OrderId,
  Customer: trim(payload.Order.CustomerName)
}
```

### Message tree mapping guidance

| IBM tree | Mule equivalent |
|---|---|
| `InputRoot.XMLNSC` | `payload` for XML payload |
| `InputRoot.JSON.Data` | `payload` for JSON payload |
| `OutputRoot.XMLNSC` | DW output body |
| `Environment.Variables.*` | `vars.*` |
| `LocalEnvironment.Destination.*` | connector attributes or variables |
| `InputExceptionList` | `error` context or On Error scopes |

## Compute conversion to SQL and database tags

When Compute nodes contain SQL logic, do **not** emit SQL inside a DataWeave script unless the SQL string is merely being prepared as text. Database actions should become Mule DB connector operations. This is the right target for IBM ESQL `PASSTHRU`, direct `SELECT`, `INSERT`, `UPDATE`, `DELETE`, or stored procedure execution.

### IBM DB logic to Mule DB mapping

| IBM ESQL / Compute pattern | MuleSoft target | Notes |
|---|---|---|
| `SET Environment.Result[] = PASSTHRU('SELECT ...', ...)` | `db:select` | Use parameterized SQL |
| `PASSTHRU('INSERT INTO ...', ...)` | `db:insert` | Return generated keys if needed |
| `PASSTHRU('UPDATE ...', ...)` | `db:update` | Use input parameters |
| `CALL proc(...)` or procedure pattern | `db:stored-procedure` | Map IN/OUT params |
| Dynamic SQL string assembly | `db:select` / `db:update` with params, or controlled string build | Avoid raw concatenation |

### Example Mule DB conversion

```xml
<db:select config-ref="DB_Config">
  <db:sql><![CDATA[
    SELECT ORDER_ID, STATUS
    FROM ORDERS
    WHERE CUSTOMER_ID = :customerId
  ]]></db:sql>
  <db:input-parameters><![CDATA[#[{ customerId: vars.customerId }]]]></db:input-parameters>
</db:select>
```

### When SQL belongs in DataWeave

The only time SQL text should be built in DataWeave is when the migration is preserving a dynamic query builder pattern and another step actually executes the generated string. Even then, it is usually better to generate structured query parameters and use the DB connector safely.

## Java and JavaCompute conversion

Java logic should not be forced into DataWeave unless it is trivial string or object mapping. If the IBM solution uses JavaCompute nodes or ESQL invokes Java classes, the Mule target should generally be one of three approaches:

| IBM Java pattern | Mule target | Best use case |
|---|---|---|
| Simple reusable helper methods | Java module invocation | Stateless utility logic |
| Large business service classes | Custom Java class called from Mule | Preserve tested code |
| Complex protocol or domain extension | Mule SDK custom connector/module | Long-term maintainable integration |

### Java conversion rules

- Keep business logic in Java if it is algorithmic, stateful, or library-heavy.
- Convert mapping logic to DataWeave when it primarily reshapes payloads.
- Convert routing decisions to Mule flow processors when they drive orchestration.
- Extract side effects such as DB calls, file writes, and HTTP calls into Mule connectors rather than embedding them in Java when possible.

### Example Java invocation in Mule

```xml
<java:invoke-static class="com.company.migration.OrderHelper" method="normalizeStatus(java.lang.String)" target="normalizedStatus">
  <java:args><![CDATA[#[payload.status]]]></java:args>
</java:invoke-static>
```

## Error handling conversion

Error handling in IBM ACE can appear through Throw nodes, catch terminals, exception lists, and failure terminals. The main flow uses a catch branch from the source node to an `Unknown Order` output queue and a separate branch from the Compute node to a Throw node.[cite:1] These should be modeled as Mule error scopes or explicit business-routing logic depending on the actual intent.[cite:1]

### Mule patterns

- Business reject path -> `choice` + queue publish
- Technical exception -> `try` / `error-handler`
- Explicit thrown error -> `raise-error`
- Unknown or dead-letter route -> publish to error queue + logger

Example:

```xml
<flow name="main-process-order-flow">
  <jms:listener config-ref="IBM_MQ_Config" destination="BTMRETAILINQ"/>
  <try>
    <!-- business logic -->
    <error-handler>
      <on-error-propagate type="ANY">
        <jms:publish config-ref="IBM_MQ_Config" destination="BTMRETAILUNKNOWNORDEROUTQ"/>
      </on-error-propagate>
    </error-handler>
  </try>
</flow>
```

## Monitor events and observability

The sample files contain `monitorEvents` sections on several nodes, including business event names such as “Retail request received,” “Item Despatched,” “Order Item Request Received,” and “Confirm Item Ordered.”[cite:1][cite:2][cite:3][cite:4] These should not be ignored during migration because they often carry business observability semantics.[cite:1][cite:2][cite:3][cite:4]

Possible Mule targets include:

- `logger` with structured JSON
- custom event publisher flow
- Anypoint Monitoring custom metrics/events
- external observability system integration

A practical migration tool should extract event names, correlation fields, and data locations and offer a pluggable observability target model.

## Deterministic rules vs LLM usage

The best architecture is hybrid. Flow graph parsing and most palette conversion are deterministic; DataWeave generation from non-trivial ESQL is where LLMs add the most value.

### Use deterministic conversion for

- `.msgflow` parsing
- node and edge extraction
- queue linkage
- palette mapping
- input/output connector generation
- `choice`, `scatter-gather`, and error-handler skeletons
- DB connector shell generation
- Java invocation shell generation
- validation rules and structural warnings

### Use LLMs for

- ESQL to DataWeave translation
- ESQL to Mule flow refactoring suggestions
- Java-to-idiomatic-Mule decomposition suggestions
- XPath/XQuery to DataWeave translation
- explanation or remediation for unsupported patterns

### LLM guardrails

- Always pass exact source routine text plus node metadata.
- Include message domain and expected output MIME type.
- Ask for output-only DataWeave or output-only Mule XML snippets.
- Validate the generated DWL with syntax checks before accepting it.
- Compare generated fields against source field inventory to catch omissions.

## Suggested migration pipeline

### Phase 1: Inventory

- Scan all `.msgflow`, `.subflow`, `.esql`, Java, XSD, WSDL, properties, and BAR descriptors.
- Build artifact registry.
- Extract queue, topic, endpoint, and database dependencies.

### Phase 2: Parse and graph build

- Parse nodes and edges from XMI.
- Build per-flow graph.
- Build cross-flow linkage graph using transport names and references.
- Compute strongly connected components and disconnected sets.

### Phase 3: Classification

- Classify flows into linear, fan-out, request-response, aggregation, or error-heavy patterns.
- Classify Compute nodes into mapping, routing, DB, Java, or mixed logic.

### Phase 4: Conversion

- Convert transport nodes and orchestration skeletons deterministically.
- Convert ESQL mappings to DWL.
- Convert SQL-bearing logic to DB connector operations.
- Convert Java-bearing logic to Java helper invocation or connector/module strategy.

### Phase 5: Validation

- Validate Mule XML structure.
- Validate DataWeave syntax.
- Compare source and target field coverage.
- Produce migration confidence score and manual review list.

### Phase 6: Packaging

- Emit Mule app structure.
- Write config YAML/properties.
- Generate connector configs, reusable subflows, and test scaffolding.

## Sample interpretation of attached flows

### Main process order flow

This flow contains one inbound MQ source on `BTMRETAILINQ`, one Compute node, three outbound MQ branches for order item, stock check, and purchase item requests, three additional MQ response inputs, one final outbound response queue, one unknown-order outbound queue, and one Throw node.[cite:1] Structurally, it is an orchestration flow with branch fan-out and multiple response entry points, so it should not be flattened into one linear Mule chain.[cite:1]

### Order item request flow

This flow is a simple transport-transform-transport chain: MQ input from `BTMRETAILORDERITEMINQ`, one Compute node, then MQ output to `BTMRETAILORDERITEMDESPATCHINQ`.[cite:4] This is an ideal candidate for deterministic conversion into `listener -> transform -> publish`.[cite:4]

### Order item despatch flow

This flow follows the same linear pattern, consuming `BTMRETAILORDERITEMDESPATCHINQ`, running one Compute, and publishing to `BTMRETAILORDERITEMDESPATCHOUTQ`.[cite:2] It is a strong example of a reusable palette-chain template.[cite:2]

### Order item response flow

This flow consumes `BTMRETAILORDERITEMDESPATCHOUTQ`, runs one Compute node, and publishes to `BTMRETAILORDERITEMOUTQ`.[cite:3] It completes the queue-linked chain that begins in the main orchestration flow and passes through two intermediate flows.[cite:1][cite:2][cite:3][cite:4]

## Implementation blueprint

### Recommended internal entities

| Entity | Key fields |
|---|---|
| `FlowArtifact` | `id`, `name`, `path`, `graph`, `entryNodes`, `warnings` |
| `NodeArtifact` | `id`, `type`, `label`, `properties`, `esqlRef`, `javaRef` |
| `EdgeArtifact` | `sourceId`, `sourceTerminal`, `targetId`, `targetTerminal` |
| `TransportLink` | `kind`, `name`, `producer`, `consumer` |
| `ComputeClassification` | `kind`, `features`, `sourceRoutine`, `confidence` |
| `ConversionUnit` | `muleFragment`, `dwlFiles`, `javaFiles`, `manualActions` |

### Recommended processing order

1. Parse project artifacts.
2. Build queue and endpoint registry.
3. Build flow graphs.
4. Detect entry nodes and disconnected components.
5. Run BFS serialization planning.
6. Run DFS dependency and cycle analysis.
7. Resolve Compute source code.
8. Classify Compute intent.
9. Generate Mule XML, DWL, DB operations, and Java invocation shells.
10. Validate and score.

## Final engineering recommendations

A production-grade IBM ACE to MuleSoft 4 migration tool should treat flow conversion as a graph-and-semantics problem, not as text replacement. The attached files prove that even small samples already require graph traversal, queue-based cross-flow linkage, terminal-aware routing, and Compute classification.[cite:1][cite:2][cite:3][cite:4]

The best overall strategy is:

- Use **BFS** for branch-aware Mule serialization.[cite:1]
- Use **DFS** for dependency ordering and cycle analysis.[cite:1]
- Maintain explicit `visited` and `unvisited` sets for each flow, and separate entry-driven disconnected components into separate Mule flows.[cite:1]
- Build a **project-wide transport registry** so MQ queues and other transports link separate `.msgflow` files into one logical application.[cite:1][cite:2][cite:3][cite:4]
- Convert transport palettes deterministically.
- Convert pure mapping Computes into DataWeave.
- Convert SQL-bearing Computes into Mule DB connector operations.
- Convert Java-heavy Computes into Java helper calls or Mule extensions.
- Use an LLM only where the source language is semantically rich enough to justify it, especially ESQL-to-DWL translation.

This hybrid approach gives the strongest balance of correctness, explainability, and scale for enterprise migrations.
