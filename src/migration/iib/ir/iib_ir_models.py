from __future__ import annotations

from enum import Enum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from migration.iib.knowledge.models.conversion_plan import ConversionPlan


class NodeKind(str, Enum):
    MQ_INPUT = "MQInput"
    MQ_OUTPUT = "MQOutput"
    MQ_GET = "MQGet"
    JMS_INPUT = "JMSInput"
    JMS_OUTPUT = "JMSOutput"
    HTTP_INPUT = "HTTPInput"
    HTTP_REPLY = "HTTPReply"
    HTTP_REQUEST = "HTTPRequest"
    COMPUTE = "Compute"
    MAPPING = "Mapping"
    XSL_TRANSFORM = "XSLTransform"
    RESET_CONTENT_DESCRIPTOR = "ResetContentDescriptor"
    FILTER = "Filter"
    ROUTE = "Route"
    ROUTE_TO_LABEL = "RouteToLabel"
    LABEL = "Label"
    COLLECTOR = "Collector"
    AGGREGATE_CONTROL = "AggregateControl"
    AGGREGATE_REQUEST = "AggregateRequest"
    AGGREGATE_REPLY = "AggregateReply"
    SOAP_INPUT = "SOAPInput"
    SOAP_REQUEST = "SOAPRequest"
    FILE_INPUT = "FileInput"
    FILE_OUTPUT = "FileOutput"
    TCPIP_SERVER_INPUT = "TCPIPServerInput"
    TCPIP_CLIENT_INPUT = "TCPIPClientInput"
    TCPIP_CLIENT_OUTPUT = "TCPIPClientOutput"
    CALLABLE_INPUT = "CallableInput"
    CALLABLE_REPLY = "CallableReply"
    TIMEOUT_NOTIFICATION = "TimeoutNotification"
    DATABASE = "Database"
    JAVA_COMPUTE = "JavaCompute"
    TRACE = "Trace"
    THROW = "Throw"
    TRY_CATCH = "TryCatch"
    SUBFLOW = "Subflow"
    SOAP_REPLY = "SOAPReply"
    KAFKA_CONSUMER = "KafkaConsumer"
    KAFKA_PRODUCER = "KafkaProducer"
    MQTT_SUBSCRIBE = "MQTTSubscribe"
    MQTT_PUBLISH = "MQTTPublish"
    SECURITY_PEP = "SecurityPEP"
    FLOW_ORDER = "FlowOrder"
    DOT_NET_COMPUTE = "DotNETCompute"
    UNKNOWN = "Unknown"


class NodeCategory(str, Enum):
    INPUT = "input"
    OUTPUT = "output"
    TRANSFORMATION = "transformation"
    ROUTING = "routing"
    ERROR = "error"
    CONNECTOR = "connector"
    CONTROL = "control"
    UNKNOWN = "unknown"


class TaskStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


class Coordinates(BaseModel):
    x: float | None = None
    y: float | None = None


class Terminal(BaseModel):
    name: str
    terminal_type: str = "generic"
    cardinality: str | None = None


class Connection(BaseModel):
    source_node: str
    source_terminal: str = "out"
    target_node: str
    target_terminal: str = "in"
    properties: dict[str, Any] = Field(default_factory=dict)


class ComputeClassification(str, Enum):
    MAPPING = "mapping"
    ROUTING = "routing"
    DATABASE = "database"
    JAVA = "java"
    VARIABLES = "variables"
    EXCEPTION = "exception"
    TRANSPORT = "transport"
    LOGGING = "logging"
    MIXED = "mixed"


class ProcessorType(str, Enum):
    TRANSFORM = "ee:transform"
    SET_VARIABLE = "set-variable"
    CHOICE = "choice"
    DB_SELECT = "db:select"
    DB_INSERT = "db:insert"
    DB_UPDATE = "db:update"
    DB_STORED_PROCEDURE = "db:stored-procedure"
    HTTP_REQUEST = "http:request"
    MQ_PUBLISH = "ibm-mq:publish"
    JAVA_INVOKE = "java:invoke-static"
    RAISE_ERROR = "raise-error"
    LOGGER = "logger"
    FLOW_REF = "flow-ref"
    SUBFLOW_CALL = "flow-ref-subflow"


class ComputeSemanticOperation(BaseModel):
    operation_id: str
    order: int
    processor_type: str
    statement_kind: str = "UNKNOWN"
    source_index: int = 0
    source_text: str = ""
    target: str | None = None
    expression: str | None = None
    condition: str | None = None
    classifications: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    confidence: float = 1.0
    reason: str = ""
    evidence: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)
    source_ast_refs: list[str] = Field(default_factory=list)
    referenced_symbols: list[str] = Field(default_factory=list)
    read_set: list[str] = Field(default_factory=list)
    write_set: list[str] = Field(default_factory=list)
    control_dependencies: list[str] = Field(default_factory=list)
    data_dependencies: list[str] = Field(default_factory=list)
    side_effects: list[str] = Field(default_factory=list)
    tree_semantics: list[dict[str, Any]] = Field(default_factory=list)
    message_tree_summary: dict[str, Any] = Field(default_factory=dict)


class ComputeOperationGraph(BaseModel):
    node_id: str = ""
    node_name: str = ""
    esql_module: str | None = None
    esql_routine: str | None = None
    esql_source_file: str | None = None
    operations: list[ComputeSemanticOperation] = Field(default_factory=list)
    classifications: list[str] = Field(default_factory=list)
    mixed_logic: bool = False
    confidence: float = 1.0
    semantic_summary: dict[str, Any] = Field(default_factory=dict)
    unresolved_references: list[str] = Field(default_factory=list)
    message_tree_summary: dict[str, Any] = Field(default_factory=dict)


class Node(BaseModel):
    id: str = ""
    name: str = "node"
    kind: NodeKind = NodeKind.UNKNOWN
    category: NodeCategory = NodeCategory.UNKNOWN
    terminals: list[str] = Field(default_factory=list)
    terminal_details: list[Terminal] = Field(default_factory=list)
    input_terminal: str = "in"
    output_terminal: str = "out"
    failure_terminal: str = "failure"
    coordinates: Coordinates | None = None
    properties: dict[str, Any] = Field(default_factory=dict)
    configuration: dict[str, Any] = Field(default_factory=dict)
    source_file: str | None = None
    compute_operations: list[ComputeSemanticOperation] = Field(default_factory=list)
    compute_graph: ComputeOperationGraph | None = None
    conversion_plan: ConversionPlan | None = None


class ESQLStatement(BaseModel):
    statement_type: str = "UNKNOWN"
    text: str = ""
    kind: str | None = None  # alias for statement_type; populated via model_post_init
    target: str | None = None
    expression: str | None = None
    condition: str | None = None
    variables: dict[str, Any] = Field(default_factory=dict)
    children: list["ESQLStatement"] = Field(default_factory=list)

    def model_post_init(self, __context: Any) -> None:
        if self.kind and self.statement_type == "UNKNOWN":
            self.statement_type = self.kind
        if not self.kind:
            self.kind = self.statement_type


class ESQLModule(BaseModel):
    name: str
    functions: list[str] = Field(default_factory=list)
    declarations: list[str] = Field(default_factory=list)
    statements: list[ESQLStatement] = Field(default_factory=list)
    source_file: str | None = None


class Transformation(BaseModel):
    name: str
    source: str | None = None
    target: str | None = None
    logic: str | None = None
    language: str | None = None
    source_fields: list[str] = Field(default_factory=list)
    target_fields: list[str] = Field(default_factory=list)
    conditions: list[str] = Field(default_factory=list)
    functions: list[str] = Field(default_factory=list)
    loops: list[str] = Field(default_factory=list)
    esql_modules: list[ESQLModule] = Field(default_factory=list)
    source_file: str | None = None


class Connector(BaseModel):
    name: str
    connector_type: str
    node_id: str | None = None
    configuration: dict[str, Any] = Field(default_factory=dict)
    security: dict[str, Any] = Field(default_factory=dict)
    properties: dict[str, Any] = Field(default_factory=dict)


class SchemaField(BaseModel):
    name: str
    data_type: str = "string"
    required: bool = False
    repeated: bool = False
    attributes: dict[str, Any] = Field(default_factory=dict)


class Schema(BaseModel):
    name: str
    fields: list[SchemaField] = Field(default_factory=list)
    schema_type: str = "object"
    restrictions: dict[str, Any] = Field(default_factory=dict)
    source_file: str | None = None


class ServiceOperation(BaseModel):
    name: str
    input_message: str | None = None
    output_message: str | None = None
    soap_action: str | None = None
    faults: list[str] = Field(default_factory=list)
    headers: list[str] = Field(default_factory=list)
    properties: dict[str, Any] = Field(default_factory=dict)


class Service(BaseModel):
    name: str
    namespace: str | None = None
    operations: list[ServiceOperation] = Field(default_factory=list)
    bindings: list[str] = Field(default_factory=list)
    ports: list[str] = Field(default_factory=list)
    schemas: list[str] = Field(default_factory=list)
    source_file: str | None = None


class JavaAsset(BaseModel):
    source_file: str
    package: str | None = None
    classes: list[str] = Field(default_factory=list)
    methods: list[str] = Field(default_factory=list)
    imports: list[str] = Field(default_factory=list)
    jars: list[str] = Field(default_factory=list)
    uses_mb_api: bool = False
    remediation_notes: list[str] = Field(default_factory=list)


class Flow(BaseModel):
    name: str
    nodes: list[Node] = Field(default_factory=list)
    connections: list[Connection] = Field(default_factory=list)
    error_routes: list[Connection] = Field(default_factory=list)
    transactions: list[dict[str, Any]] = Field(default_factory=list)
    source: str = "IIB"
    target: str = "Mule4"
    source_file: str | None = None


class MigrationTask(BaseModel):
    id: str | None = None
    type: str
    source: str
    target_artifact: str | None = None
    dependencies: list[str] = Field(default_factory=list)
    status: TaskStatus = TaskStatus.PENDING
    retry_count: int = 0
    generated_outputs: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @property
    def task_id(self) -> str:
        return self.id or f"{self.type}:{self.source}"

    def model_post_init(self, __context: Any) -> None:
        if self.id is None:
            safe_source = str(self.source).replace("\\", "/").split("/")[-1]
            self.id = f"{self.type}:{safe_source}"


class ValidationErrorDetail(BaseModel):
    artifact: str
    message: str
    severity: str = "error"


class MigrationProject(BaseModel):
    name: str
    project_path: str
    flows: list[Flow] = Field(default_factory=list)
    subflows: list[Flow] = Field(default_factory=list)
    transformations: list[Transformation] = Field(default_factory=list)
    connectors: list[Connector] = Field(default_factory=list)
    schemas: list[Schema] = Field(default_factory=list)
    services: list[Service] = Field(default_factory=list)
    properties: dict[str, Any] = Field(default_factory=dict)
    java_assets: list[JavaAsset] = Field(default_factory=list)
    source_files: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    project_graph: "ProjectGraph | None" = None
    project_migration_plan: "ProjectMigrationPlan | None" = None

    @classmethod
    def empty(cls, project_path: Path) -> "MigrationProject":
        return cls(name=project_path.name, project_path=str(project_path))


ApplicationIR = MigrationProject
FlowIR = Flow
NodeIR = Node
TransformationIR = Transformation
ConnectorIR = Connector


def _resolve_forward_refs() -> None:
    from migration.iib.intelligence.project_graph_models import ProjectGraph, ProjectMigrationPlan

    MigrationProject.model_rebuild(
        _types_namespace={"ProjectGraph": ProjectGraph, "ProjectMigrationPlan": ProjectMigrationPlan}
    )


_resolve_forward_refs()
