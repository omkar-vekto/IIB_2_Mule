# IIB/ACE to Mule 4 Migration Accelerator

Enterprise migration accelerator for converting IBM Integration Bus / IBM App Connect Enterprise projects into Mule 4 projects.

## Architecture

The accelerator parses IIB/ACE assets into a neutral IR, plans migration tasks, routes work through a LangGraph state graph, generates Mule artifacts in parallel, validates the output, and retries repair through a fixer agent up to three times.

Pipeline:

`IIB/ACE Project -> CLI/API -> Parser + IR Builder -> Planner -> Designer -> Generator -> Parallel Generators -> Validator -> Fixer -> Mule 4 Project`

### Knowledge infrastructure

Migration knowledge is centralized so every future engine (palette, ESQL, Java, XSD, WSDL, BAR, validation, reviewer, confidence) consumes the same object model.

```
knowledge/iib/*.yaml  +  knowledge/mule/*.yaml
            ↓
    KnowledgeLoader (legacy dict API — unchanged)
            ↓
    KnowledgeRegistry (typed lookup, caching, version filter)
            ↓
    KnowledgeEntry hierarchy
            ↓
    ConversionPlan (output scaffold for future engines)
```

**KnowledgeEntry hierarchy** (`src/migration/iib/knowledge/models/`):

| Class | Status | Purpose |
|---|---|---|
| `KnowledgeEntry` | Implemented | Base metadata for any IBM artifact |
| `PaletteKnowledgeEntry` | Implemented | IBM palette node knowledge |
| `ESQLKnowledgeEntry` | Extension point | Future ESQL engine |
| `JavaKnowledgeEntry` | Implemented | IBM Java API migration knowledge |
| `XSDKnowledgeEntry` | Extension point | Future XSD engine |
| `WSDLKnowledgeEntry` | Extension point | Future WSDL engine |
| `ValidationKnowledgeEntry` | Extension point | Future validation catalog |
| `ConnectorKnowledgeEntry` | Partial | Loaded from `iib_connectors.yaml` |
| `RuntimeKnowledgeEntry` | Partial | Transaction modes from `transactions.yaml` |
| `BARKnowledgeEntry` | Extension point | Future BAR engine |

**KnowledgeRegistry** (`src/migration/iib/knowledge/registry.py`):

- Loads palette entries from existing `knowledge/iib/nodes.yaml` via `palette_adapter`
- Caches typed entries; supports `register()` for custom artifacts
- Version-aware lookup via `supported_versions`
- `create_conversion_plan()` scaffolds an empty plan with review hints

**ConversionPlan** (`src/migration/iib/knowledge/models/conversion_plan.py`):

Structured output every future conversion engine will produce: processors, global configurations, dependencies, namespaces, validation tasks, warnings, confidence, manual actions, and review items.

**Backward compatibility:** `KnowledgeLoader` dict APIs (`get_node`, `get_migration_pattern`, etc.) are unchanged. New typed access: `loader.registry` and `loader.get_palette_knowledge()`. Generators are not modified in this phase.

### Palette Conversion Engine

The planning layer between knowledge and XML generation lives in `src/migration/iib/engines/`.

```
Node IR + PaletteKnowledgeEntry + MigrationContext
            ↓
    PaletteConversionEngine
            ↓
       ConversionPlan
            ↓
   (future) XML rendering
            ↓
   (current) MuleXMLGenerator legacy path
```

**Pipeline (deterministic, no XML emitted):**

1. Resolve palette knowledge from registry
2. Validate required properties
3. Resolve runtime/transaction behaviour
4. Plan processors (Compute uses existing `compute_graph` — no re-classification)
5. Plan global configurations (deduplicated)
6. Plan Maven dependencies (deduplicated)
7. Plan XML namespaces (deduplicated)
8. Plan validation tasks, review items, manual actions
9. Compute plan confidence

**Supported palette nodes (Phase 1):** `MQInput`, `MQOutput`, `Compute`, `Throw`, `Trace`, `Filter`, `HTTPInput`, `HTTPRequest`, `Database`, `FileInput`, `FileOutput`, `JavaCompute`. All other nodes continue using legacy generator behaviour.

**Hybrid execution:** `MuleXMLGenerator(use_conversion_plans=True)` or env `ENABLE_CONVERSION_PLANS=true` attaches `ConversionPlan` objects to `Node.conversion_plan` and renders XML via `ConversionPlanRenderer` for supported nodes. Default is off — legacy `_component()` path only.

### ConversionPlanRenderer

The renderer (`src/migration/iib/generators/conversion_plan_renderer.py`) converts `ConversionPlan` objects into Mule XML fragments. It has no IBM node knowledge — only `PlannedProcessor`, `PlannedGlobalConfig`, and `PlannedNamespace` objects.

```
Node IR → PaletteConversionEngine → ConversionPlan
                                        ↓
                              ConversionPlanRenderer
                                        ↓
                                   Mule XML
```

**Processor renderers** (`processor_renderers.py`): one function per planned processor type (`ibm-mq:listener`, `http:request`, `db:select`, `choice`, etc.). Compute operation graph processors (with `source_operation_ids`) delegate to `ComputeProcessorGenerator.render_from_planned_operation()`.

**Hybrid rendering in `MuleXMLGenerator._component()`:**

```
if use_conversion_plans and node.conversion_plan:
    ConversionPlanRenderer.render(plan)
else:
    legacy _component() / KB pattern / hardcoded branches
```

Graph traversal (flow splitting, scatter-gather, choice routing, error routes) remains in `MuleXMLGenerator`. The renderer only converts a single node's plan to XML.

**Migration roadmap:**

| Phase | Status |
|---|---|
| Knowledge Object Model + Registry | Done |
| PaletteConversionEngine (planning) | Done |
| ConversionPlanRenderer (hybrid XML) | Done — 12 supported palette nodes |
| GlobalConfigGenerator from plans | Planned |
| Remaining palette nodes | Planned |
| Remove legacy `_component()` branches | After all nodes validated |

Legacy rendering can be removed only when every palette node type is covered by the plan pipeline and regression tests pass without hardcoded branches.

**Migration strategy:** As each node type is validated, `_component()` branches will be replaced to render from `ConversionPlan` instead of hardcoded mappings. Until then, plans are available for reporting, validation, and review tooling.

### ESQL Semantic Analysis

The semantic engine (`src/migration/iib/semantic/`) enriches the existing Compute operation graph without replacing the parser or `ComputeDecisionEngine`.

```
ESQL Source (existing parser)
        ↓
   ESQLStatement AST
        ↓
  Symbol Table + Reference Resolution
        ↓
  Control Flow Graph (CFG)
        ↓
  Data Flow Graph (DFG)
        ↓
  Side Effect Detection
        ↓
  Operation Graph Enricher → ComputeSemanticOperation
```

**Pipeline components:**

| Module | Purpose |
|---|---|
| `semantic_analyzer.py` | Orchestrates symbol table, CFG, DFG, dead-code marking |
| `esql_semantic_models.py` | `Symbol`, `StatementSemantics`, `ESQLSemanticAnalysis` |
| `tree_refs.py` | InputRoot/OutputRoot/Environment tree read-write extraction |
| `operation_graph_enricher.py` | Attaches read/write sets, dependencies, side effects to operations |

**Enriched operation fields** (backward compatible — all default to empty):

- `source_ast_refs` — statement indices (`stmt_0`, `stmt_1`, …)
- `referenced_symbols`, `read_set`, `write_set`
- `control_dependencies`, `data_dependencies`
- `side_effects` — `database`, `java`, `transport`, `propagate`, `exception`, `environment_write`, `output_tree_write`

**Graph-level fields:** `semantic_summary`, `unresolved_references`

Wiring: `ComputeDecisionEngine.classify()` calls `enrich_operation_graph()` after `_build_operations()`. Existing classification, processor types, and ConversionPlan compatibility are unchanged.

### Enterprise ESQL Coverage

The parser (`parsers/esql_parser.py`), semantic engine, classifier, and DataWeave generator have been extended for enterprise IBM ACE/IIB ESQL without replacing the existing pipeline.

**Supported statement kinds** (deterministic translation):

| ESQL | Translation |
|---|---|
| `SET` / `DECLARE` | DataWeave fields / `set-variable` |
| `MOVE` | DataWeave reference copy |
| `CREATE FIELD` / `CREATE LASTCHILD` / `FIRSTCHILD` / `NEXTSIBLING` / `PREVIOUSSIBLING` | Nested DataWeave output construction |
| `CREATE ... PARSE` | `read()` for XMLNSC/JSON payloads |
| `DELETE FIELD` | Output key omission (comment + null guard) |
| `IF` / `CASE` / `WHILE` / `FOR` / `LOOP` / `REPEAT` | Conditional objects / `map` |
| `PROPAGATE` | `flow-ref` (terminal routing) |
| `PASSTHRU` / `SELECT` / `INSERT` / `UPDATE` / `DELETE` | `db:*` connectors |
| `CALL Module.Proc()` | `flow-ref-subflow` |
| `THROW` / `SIGNAL` / `RESIGNAL` | `raise-error` |
| `RETURN TRUE` | Ignored (compute boilerplate); `RETURN FALSE` → stop propagation |

**Supported functions** (via `knowledge/iib/esql_functions.yaml` + `DataWeaveGenerator`): `CAST`, `COALESCE`, `TRIM`, `SUBSTRING`, `POSITION`, `UPPER`, `LOWER`, `REPLACE`, `OVERLAY`, `EXISTS`, `CARDINALITY`, `CURRENT_DATE`/`TIME`/`TIMESTAMP`, `XMLPARSE`, `FIELDNAME`, `FIELDVALUE`, `IDENTITY`, and math/string builtins.

**Validation** (`semantic/esql_validator.py`): flags unsupported `RAW` statements, partial constructs, and manual-review items using `knowledge/iib/esql_coverage.yaml`.

**Known limitations** (not implemented — flagged for manual review):

- `BROKER SCHEMA`, `ASBITSTREAM`, `LASTMOVE`, MRM/DFDL binary parsing
- `DECLARE HANDLER` (partial — parsed, error-handler wiring manual)
- `SHARED ROW` shared-state semantics (partial)
- Complex namespace-qualified XML attributes (`@` paths) — basic XMLNSC paths supported

Coverage registry: `knowledge/iib/esql_coverage.yaml`. Tests: `tests/test_esql_enterprise_coverage.py` (70+ patterns).

### Message Tree Knowledge Engine

The message tree engine (`src/migration/iib/knowledge/message_tree_registry.py`, `knowledge/iib/message_trees.yaml`) teaches the semantic layer **what tree references mean** at runtime.

```
ESQL tree path (InputRoot.JSON.Data)
        ↓
  MessageTreeRegistry (YAML knowledge)
        ↓
  EnrichedTreeReference (operation kind, Mule equivalent, effects)
        ↓
  ComputeSemanticOperation.tree_semantics
        ↓
  ConversionPlan.metadata / PlannedProcessor.metadata
```

**Knowledge model** (`knowledge/models/message_tree.py`):

| Field | Purpose |
|---|---|
| `purpose`, `runtime_behaviour` | What the tree/domain represents in ACE |
| `read_semantics`, `write_semantics` | Access semantics |
| `scope`, `lifetime`, `mutability` | Flow/message/shared lifetime |
| `transport_effects`, `payload_effects` | Runtime side effects |
| `mule_equivalent`, `mule_expression_template` | Mule mapping (`payload`, `vars`, `attributes.headers`) |
| `output_mime_type` | MIME for OutputRoot domains (e.g. `application/xml`) |
| `validation_rules`, `manual_review_rules` | Knowledge-driven validation |

**Operation classification:** `payload_read`, `payload_write`, `variable_read`, `variable_write`, `header_read`, `header_write`, `transport_metadata_read`, `error_information`, etc.

**Registry lookup:** by tree name, domain, field path (longest-prefix). Access via `KnowledgeRegistry.message_trees`, `get_message_tree()`, `resolve_message_tree_path()`.

**Validation:** unsupported trees, unknown domains, unsafe InputRoot writes, potential payload loss, Shared variable persistence warnings.

**Integration:** `enrich_graph_message_trees()` runs inside `enrich_operation_graph()`. `PaletteConversionEngine` enriches Compute `ConversionPlan` processors with `message_tree` metadata.

### Java Migration Engine

The Java migration engine (`src/migration/iib/java/`) analyzes JavaCompute nodes and Java helper classes using the IBM API knowledge catalog (`knowledge/iib/java_apis.yaml`).

```
Java Source / JavaAsset
        ↓
JavaMigrationAnalyzer
        ↓
JavaApiRegistry (YAML knowledge)
        ↓
JavaMigrationAnalysis (strategies, helper plans, dependencies)
        ↓
enrich_java_conversion_plan() → ConversionPlan metadata
```

**Knowledge model** (`knowledge/models/java_knowledge.py`): `JavaKnowledgeEntry` with API name, package, migration strategy, Mule equivalent, replacement class, helper rules, dependency requirements, validation and confidence rules.

**Migration strategies:** `keep_java_helper`, `convert_to_dataweave`, `replace_mule_connector`, `replace_mule_processor`, `java_module`, `generate_wrapper`, `manual_migration`.

**Analysis output:** API usages, import analysis, feature detection (database, HTTP, MQ, reflection, etc.), `HelperClassPlan` objects (planning only — no code generation yet), dependency recommendations, validation issues.

**Integration:** `PaletteConversionEngine` calls `enrich_java_conversion_plan()` for `JavaCompute` nodes. Access via `KnowledgeRegistry.java_apis` and `get_java_api()`.

### Enterprise Schema & API Migration Engine

The schema engine (`src/migration/iib/schema/`) migrates XSD, WSDL, and classifies DFDL/MRM assets into reusable Mule API artifacts.

```
XSD/WSDL IR (existing parsers)
        ↓
SchemaAnalyzer + SchemaKnowledgeRegistry
        ↓
RamlGenerationEngine (XSD → RAML types/libraries/examples)
WsdlApiEngine (WSDL → APIKit SOAP / WSC plans)
DfdlMrmClassifier (manual-review recommendations)
        ↓
SchemaMigrationEngine → project.metadata.schema_migration
        ↓
schema_plan_enricher → ConversionPlan.metadata (SOAP nodes)
```

**Knowledge catalogs:** `knowledge/iib/xsd_schemas.yaml`, `wsdl_services.yaml`, `dfdl_mrm.yaml`

**Registry:** `KnowledgeRegistry.schemas` (`SchemaKnowledgeRegistry`) — type mappings, namespace/import resolution, WSDL pattern lookup.

**XSD → RAML:** Data types, libraries, examples, enumerations, inheritance (extension), choice/sequence containers, namespace annotations.

**WSDL → Mule API:** `apikit-soap:config` + `apikit-soap:router` (provider); `wsc:config` + `wsc:consume` (consumer); operations, SOAP actions, faults, headers.

**Validation:** missing namespaces, broken imports, circular references, orphan WSDL, missing schema links.

**DFDL/MRM:** Classified as `manual_review` with migration recommendations (no file parser yet).

**Integration:** `IIBIRBuilder.build()` calls `build_schema_migration()` when schemas or services exist. `enrich_conversion_plans_with_schema_context()` attaches summary to node plans.

Tests: `tests/test_schema_migration_engine.py`

### Enterprise Reviewer & Verification Engine

The verification engine (`src/migration/iib/verification/`) produces evidence-driven migration reports by aggregating existing engine outputs — no duplicate semantic analysis.

```
MigrationProject IR (post-build)
        ↓
ArtifactReviewers (flows, nodes, compute, java, schema, transport)
        ↓
CoverageAnalyzer + ConfidenceEngine
        ↓
ValidationAggregator (semantic, java, schema, intelligence, plan tasks)
        ↓
MigrationReportBuilder + ProjectDashboard
        ↓
project.metadata.verification_report (JSON)
```

**Models** (`verification_models.py`): `Evidence`, `NodeReview`, `FlowReview`, `ComputeReview`, `JavaReview`, `SchemaReview`, `CoverageSummary`, `ConfidenceBreakdown`, `MigrationReport`, `ProjectDashboard`, `ProjectReview`.

**Coverage dimensions:** nodes, flows, compute, ESQL, Java, schema, transport, connectors, API, project.

**Evidence chain:** source node → semantic operations → ConversionPlan processors → validation tasks.

**Integration:** `IIBIRBuilder.build()` calls `build_verification_report()` after project intelligence and schema migration. Reads `ConversionPlan.validation_tasks` / `review_items` without modifying plans.

Tests: `tests/test_verification_engine.py`

### Project Intelligence Engine

The project intelligence engine (`src/migration/iib/intelligence/`) understands the **entire IBM application** from existing `MigrationProject` IR — no duplicate parsing.

```
MigrationProject IR (post-build)
        ↓
ArtifactInventoryBuilder
        ↓
DependencyGraphBuilder + TransportLinks
        ↓
SharedAssetAnalyzer + RiskAnalyzer + Validator
        ↓
ProjectMigrationPlanner
        ↓
ProjectGraph + ProjectMigrationPlan on MigrationProject
        ↓
ConversionPlan.metadata.project_context (when plans exist)
```

**Models** (`project_graph_models.py`): `ProjectGraph`, `ArtifactRef`, `DependencyEdge`, `TransportLink`, `SharedAsset`, `RiskItem`, `ProjectMigrationPlan`, `MigrationPhase`.

**Knowledge catalog** (`knowledge/iib/project_intelligence.yaml`): supported artifact types, risk rules, Mule reuse recommendations.

**Capabilities:**
- Artifact inventory for flows, subflows, ESQL, Java, XSD, WSDL, BAR, policies, queues, HTTP endpoints, databases
- Dependency graph: flow→node→ESQL/Java/queue/HTTP/subflow/schema links + transitive closure
- Shared asset detection with Mule reuse recommendations
- Migration phases and ordered migration plan with confidence
- Risk analysis: dead artifacts, orphan transport, circular deps, high-risk Java, unsupported assets
- ConversionPlan enrichment via `metadata.project_context` (backward compatible)

**Integration:** `IIBIRBuilder.build()` calls `build_project_intelligence()` after `link_compute_nodes()`. `PaletteConversionEngine.convert_project()` enriches existing plans with project context.

- `.msgflow` and `.subflow`: flow name, nodes, terminals, connections, properties
- `.esql`: modules, functions, declarations, SET/MOVE/CREATE/DELETE/IF/CASE/loops/DML/THROW/PROPAGATE/CALL/SIGNAL statements
- `.map`: source fields, target fields, conditions, functions, loops
- `.xsd`: elements, complex types, simple types, attributes, restrictions, arrays
- `.wsdl`: services, operations, messages, bindings
- `.java`: JavaCompute support inventory
- `.properties`, `.yaml`, `.json`: configuration inventory

## Generated Mule Project

```text
output/
  mule-project/
    pom.xml
    src/main/mule/application.xml
    src/main/resources/application.yaml
    src/main/resources/api.raml
    src/main/resources/dwl/transformations.dwl
```

## CLI

```bash
pip install -r requirements.txt
python main.py migrate --input path/to/iib-project --output output/mule-project
```

## API

```bash
uvicorn api.migration_controller:app --reload
```

```http
POST /migration/iib-to-mule
Content-Type: application/json

{
  "inputPath": "path/to/iib-project",
  "outputPath": "output/mule-project"
}
```

## LLM Configuration

LLM-assisted design and repair use LiteLLM settings from `.env` and `config/llm_config.yaml`. The default is Gemini:

```bash
GEMINI_API_KEY=replace-with-your-gemini-api-key
GEMINI_MODEL=gemini-3-flash-preview
LLM_PROVIDER=gemini
```

Set `VERTEX_AI=TRUE` to use Vertex AI, or set `LLM_PROVIDER=openai` / `LLM_PROVIDER=anthropic` with the corresponding API key and model. If credentials are unavailable, the accelerator keeps running with deterministic fallbacks.

## Core Conversion Rules

- `MQInput` -> `ibm-mq:listener`
- `MQOutput` -> `ibm-mq:publish`
- `HTTPInput` -> `http:listener`
- `HTTPRequest` -> `http:request`
- `Compute` and `Mapping` -> `ee:transform`
- `Filter` and `Route` -> `choice`
- `Subflow` -> `flow-ref`
- `Database` -> `db` connector
- `FileInput` and `FileOutput` -> `file` connector
- `Trace` -> `logger`
- `Throw` -> `raise-error`
