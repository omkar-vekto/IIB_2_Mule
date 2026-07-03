"""Enterprise test suite – 20 migration patterns.

Tests cover:
  1.  MQ listener → listener
  2.  MQ output → publish
  3.  HTTP listener → HTTP listener
  4.  HTTP request → HTTP request
  5.  SOAP input → APIKit
  6.  SOAP request → WSC consume
  7.  File input → File listener
  8.  Database node → db:select
  9.  ESQL string functions → DataWeave
  10. ESQL date functions → DataWeave
  11. ESQL conditionals (IF/ELSE)
  12. ESQL loops → DW map
  13. Error handling (TryCatch/Throw)
  14. Aggregation nodes → scatter-gather
  15. Java compute → java:invoke
  16. Graphical mapping parser
  17. BAR file analysis
  18. Knowledge base loader
  19. POM generation with connectors
  20. Global config generation
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))

from migration.iib.ir.iib_ir_models import (
    Connection, Connector, ESQLModule, ESQLStatement, Flow, JavaAsset,
    MigrationProject, Node, NodeKind, Schema, Service, Transformation,
)
from migration.iib.parsers.msgflow_parser import MsgflowParser
from migration.iib.parsers.esql_parser import ESQLParser
from migration.iib.parsers.map_parser import MappingParser
from migration.iib.parsers.bar_parser import BARParser
from migration.iib.generators.mule_xml_generator import MuleXMLGenerator
from migration.iib.generators.dataweave_generator import DataWeaveGenerator
from migration.iib.generators.pom_generator import PomGenerator
from migration.iib.generators.global_config_generator import GlobalConfigGenerator
from migration.iib.generators.error_handler_generator import ErrorHandlerGenerator
from migration.iib.knowledge.loader import KnowledgeLoader


# ---------------------------------------------------------------------------
# Test 1: MQ Listener
# ---------------------------------------------------------------------------
def test_01_mq_listener():
    flow = Flow(name="MQOrderFlow", nodes=[Node(name="MQ Input", kind=NodeKind.MQ_INPUT, configuration={"queueName": "ORDER.IN"})])
    project = MigrationProject(name="test", project_path=".", flows=[flow])
    gen = MuleXMLGenerator()
    xml = gen.generate(project)
    assert "ibm-mq:listener" in xml
    assert "ORDER.IN" in xml
    assert 'config-ref="ibmMqConfig"' in xml


# ---------------------------------------------------------------------------
# Test 2: MQ Output publish
# ---------------------------------------------------------------------------
def test_02_mq_publish():
    flow = Flow(name="MQOutFlow", nodes=[Node(name="MQ Output", kind=NodeKind.MQ_OUTPUT, configuration={"queueName": "ORDER.OUT"})])
    project = MigrationProject(name="test", project_path=".", flows=[flow])
    gen = MuleXMLGenerator()
    xml = gen.generate(project)
    assert "ibm-mq:publish" in xml
    assert "ORDER.OUT" in xml


# ---------------------------------------------------------------------------
# Test 3: HTTP Listener
# ---------------------------------------------------------------------------
def test_03_http_listener():
    flow = Flow(name="HTTPFlow", nodes=[Node(name="HTTP Input", kind=NodeKind.HTTP_INPUT, configuration={"path": "/api/orders", "httpMethodRestriction": "POST"})])
    project = MigrationProject(name="test", project_path=".", flows=[flow])
    gen = MuleXMLGenerator()
    xml = gen.generate(project)
    assert "http:listener" in xml
    assert "/api/orders" in xml
    assert "POST" in xml


# ---------------------------------------------------------------------------
# Test 4: HTTP Request
# ---------------------------------------------------------------------------
def test_04_http_request():
    flow = Flow(name="HTTPReqFlow", nodes=[Node(name="HTTP Request", kind=NodeKind.HTTP_REQUEST, configuration={"httpMethod": "GET", "path": "/backend"})])
    project = MigrationProject(name="test", project_path=".", flows=[flow])
    gen = MuleXMLGenerator()
    xml = gen.generate(project)
    assert "http:request" in xml
    assert "GET" in xml


# ---------------------------------------------------------------------------
# Test 5: SOAP Input → APIKit Router
# ---------------------------------------------------------------------------
def test_05_soap_input():
    flow = Flow(name="SOAPFlow", nodes=[Node(name="SOAP Input", kind=NodeKind.SOAP_INPUT)])
    project = MigrationProject(name="test", project_path=".", flows=[flow])
    gen = MuleXMLGenerator()
    xml = gen.generate(project)
    assert "apikit-soap:router" in xml


# ---------------------------------------------------------------------------
# Test 6: SOAP Request → WSC Consume
# ---------------------------------------------------------------------------
def test_06_soap_request():
    flow = Flow(name="SOAPReqFlow", nodes=[Node(name="SOAP Request", kind=NodeKind.SOAP_REQUEST, configuration={"operation": "getOrder"})])
    project = MigrationProject(name="test", project_path=".", flows=[flow])
    gen = MuleXMLGenerator()
    xml = gen.generate(project)
    assert "wsc:consume" in xml
    assert "getOrder" in xml


# ---------------------------------------------------------------------------
# Test 7: File Input → File Listener
# ---------------------------------------------------------------------------
def test_07_file_input():
    flow = Flow(name="FileFlow", nodes=[Node(name="File Input", kind=NodeKind.FILE_INPUT, configuration={"inputDirectory": "/data/in"})])
    project = MigrationProject(name="test", project_path=".", flows=[flow])
    gen = MuleXMLGenerator()
    xml = gen.generate(project)
    assert "file:listener" in xml
    assert "/data/in" in xml


# ---------------------------------------------------------------------------
# Test 8: Database → db:select
# ---------------------------------------------------------------------------
def test_08_database():
    flow = Flow(name="DBFlow", nodes=[Node(name="DB Select", kind=NodeKind.DATABASE, configuration={"sql": "SELECT id FROM orders WHERE active = 1"})])
    project = MigrationProject(name="test", project_path=".", flows=[flow])
    gen = MuleXMLGenerator()
    xml = gen.generate(project)
    assert "db:select" in xml
    assert "SELECT id FROM orders" in xml


# ---------------------------------------------------------------------------
# Test 9: ESQL string functions → DataWeave
# ---------------------------------------------------------------------------
def test_09_esql_string_functions():
    gen = DataWeaveGenerator()
    stmt1 = ESQLStatement(kind="SET", target="OutputRoot.JSON.Data.name", expression="UPPER(InputRoot.JSON.Data.name)")
    stmt2 = ESQLStatement(kind="SET", target="OutputRoot.JSON.Data.code", expression="LOWER(InputRoot.JSON.Data.code)")
    stmt3 = ESQLStatement(kind="SET", target="OutputRoot.JSON.Data.size", expression="LENGTH(InputRoot.JSON.Data.text)")
    stmt4 = ESQLStatement(kind="SET", target="OutputRoot.JSON.Data.full", expression="InputRoot.JSON.Data.first || ' ' || InputRoot.JSON.Data.last")

    for stmt in [stmt1, stmt2, stmt3, stmt4]:
        result = gen._stmt_to_dw_field(stmt)
        assert result is not None, f"Expected DW output for {stmt.expression}"

    assert "upper(" in gen._stmt_to_dw_field(stmt1)
    assert "lower(" in gen._stmt_to_dw_field(stmt2)
    assert "sizeOf(" in gen._stmt_to_dw_field(stmt3)
    assert "++" in gen._stmt_to_dw_field(stmt4)


# ---------------------------------------------------------------------------
# Test 10: ESQL date functions → DataWeave
# ---------------------------------------------------------------------------
def test_10_esql_date_functions():
    gen = DataWeaveGenerator()
    stmt1 = ESQLStatement(kind="SET", target="OutputRoot.JSON.Data.today", expression="CURRENT_DATE")
    stmt2 = ESQLStatement(kind="SET", target="OutputRoot.JSON.Data.ts", expression="CURRENT_TIMESTAMP")
    stmt3 = ESQLStatement(kind="SET", target="OutputRoot.JSON.Data.amount", expression="ROUND(InputRoot.JSON.Data.price, 2)")

    r1 = gen._stmt_to_dw_field(stmt1)
    r2 = gen._stmt_to_dw_field(stmt2)
    r3 = gen._stmt_to_dw_field(stmt3)

    assert r1 is not None
    assert "now()" in r1
    assert r2 is not None
    assert "now()" in r2
    assert r3 is not None


# ---------------------------------------------------------------------------
# Test 11: ESQL IF/ELSE → DataWeave
# ---------------------------------------------------------------------------
def test_11_esql_if_else():
    gen = DataWeaveGenerator()
    # IF condition
    child_true = ESQLStatement(kind="SET", target="OutputRoot.JSON.Data.priority", expression="'HIGH'")
    child_false = ESQLStatement(kind="SET", target="OutputRoot.JSON.Data.priority", expression="'LOW'", children=[])
    else_stmt = ESQLStatement(kind="ELSE", children=[child_false])
    if_stmt = ESQLStatement(kind="IF", condition="InputRoot.JSON.Data.urgent = TRUE", children=[child_true, else_stmt])
    result = gen._stmt_to_dw_field(if_stmt)
    assert result is not None
    assert "if (" in result


# ---------------------------------------------------------------------------
# Test 12: ESQL loops → DataWeave map
# ---------------------------------------------------------------------------
def test_12_esql_loop_to_map():
    gen = DataWeaveGenerator()
    inner = ESQLStatement(kind="SET", target="OutputRoot.JSON.Data.items[i].name", expression="InputRoot.JSON.Data.items[i].name")
    loop_stmt = ESQLStatement(kind="WHILE", expression="InputRoot.JSON.Data.items[]", children=[inner])
    result = gen._stmt_to_dw_field(loop_stmt)
    assert result is not None
    assert "map" in result


# ---------------------------------------------------------------------------
# Test 13: Error handling nodes
# ---------------------------------------------------------------------------
def test_13_error_handling():
    throw_node = Node(name="Throw Error", kind=NodeKind.THROW, configuration={"exceptionName": "APP:VALIDATION_ERROR", "message": "Invalid input"})
    trycatch_node = Node(name="TryCatch", kind=NodeKind.TRY_CATCH)
    flow = Flow(name="ErrorFlow", nodes=[trycatch_node, throw_node])
    project = MigrationProject(name="test", project_path=".", flows=[flow])
    gen = MuleXMLGenerator()
    xml = gen.generate(project)
    assert "raise-error" in xml
    assert "APP:VALIDATION_ERROR" in xml
    assert "<try" in xml
    assert "error-handler" in xml


# ---------------------------------------------------------------------------
# Test 14: Aggregation → scatter-gather
# ---------------------------------------------------------------------------
def test_14_aggregation_scatter_gather():
    agg = Node(name="AggregateControl", kind=NodeKind.AGGREGATE_CONTROL, configuration={"timeout": "5000"})
    flow = Flow(name="AggFlow", nodes=[agg])
    project = MigrationProject(name="test", project_path=".", flows=[flow])
    gen = MuleXMLGenerator()
    xml = gen.generate(project)
    assert "scatter-gather" in xml


# ---------------------------------------------------------------------------
# Test 15: JavaCompute annotation
# ---------------------------------------------------------------------------
def test_15_java_compute():
    java_node = Node(name="JavaCompute", kind=NodeKind.JAVA_COMPUTE, configuration={"javaClass": "com.example.OrderTransform"})
    flow = Flow(name="JavaFlow", nodes=[java_node])
    project = MigrationProject(name="test", project_path=".", flows=[flow])
    gen = MuleXMLGenerator()
    xml = gen.generate(project)
    assert "java:invoke-static" in xml
    assert "com.example.OrderTransform" in xml


# ---------------------------------------------------------------------------
# Test 16: Map parser
# ---------------------------------------------------------------------------
def test_16_map_parser():
    xml_content = """<?xml version="1.0"?>
<mapping>
  <move sourceField="firstName" targetField="givenName"/>
  <assign targetField="status" value="ACTIVE"/>
  <concatOp targetField="fullName">
    <source sourceField="firstName"/>
    <source sourceField="lastName"/>
  </concatOp>
</mapping>"""
    parser = MappingParser()
    result = parser.parse_content(xml_content, source="test.map")
    assert len(result["moves"]) >= 1
    assert result["moves"][0]["source"] == "firstName"
    assert result["moves"][0]["target"] == "givenName"


# ---------------------------------------------------------------------------
# Test 17: BAR parser with synthetic ZIP
# ---------------------------------------------------------------------------
def test_17_bar_parser(tmp_path: Path):
    import io, zipfile
    bar_path = tmp_path / "test.bar"
    with zipfile.ZipFile(bar_path, "w") as zf:
        broker_xml = """<?xml version="1.0"?>
<broker:BrokerProperties xmlns:broker="http://www.ibm.com/broker">
  <broker:flow name="OrderFlow" queueName="ORDER.IN"/>
</broker:BrokerProperties>"""
        zf.writestr("META-INF/broker.xml", broker_xml)
        props = "OrderFlow#MQ Input.queueName=ORDER.IN.NEW\nOrderFlow#MQ Output.queueName=ORDER.OUT.NEW\n"
        zf.writestr("overrides.properties", props)
        zf.writestr("OrderFlow.msgflow", "<flow/>")

    parser = BARParser()
    result = parser.parse(bar_path)
    assert result["bar_file"].endswith(".bar")
    assert len(result["overrides"]) >= 2
    assert result["top_level_flows"] == ["OrderFlow.msgflow"]
    assert result["mule_yaml_profiles"]["default"].get("ibmmq.queue.input") == "ORDER.IN.NEW"


# ---------------------------------------------------------------------------
# Test 18: Knowledge base loader
# ---------------------------------------------------------------------------
def test_18_knowledge_base():
    kb = KnowledgeLoader()
    node = kb.get_node("MQInput")
    assert node is not None
    assert node["mule_equivalent"] == "ibm-mq:listener"
    assert kb.is_automatable("MQInput") is True
    assert kb.is_automatable("DotNETCompute") is False

    dw_upper = kb.esql_to_dw("UPPER")
    assert dw_upper is not None
    assert "upper" in dw_upper.lower()

    stats = kb.automation_stats(["MQInput", "MQOutput", "HTTPInput", "DotNETCompute", "Compute"])
    # MQInput=True, MQOutput=True, HTTPInput=True, Compute=True, DotNETCompute=False
    assert stats["automatable"] >= 3
    assert stats["manual"] >= 1


# ---------------------------------------------------------------------------
# Test 19: POM generation with dynamic dependencies
# ---------------------------------------------------------------------------
def test_19_pom_generation():
    connectors = [
        Connector(connector_type="ibm-mq:listener", name="MQ", configuration={}),
        Connector(connector_type="db:select", name="DB", configuration={"url": "jdbc:oracle:thin@//host:1521/xe"}),
        Connector(connector_type="file:listener", name="File", configuration={}),
    ]
    project = MigrationProject(name="test-app", project_path=".", connectors=connectors)
    gen = PomGenerator()
    pom = gen.generate(project)
    assert "mule-ibm-mq-connector" in pom
    assert "mule-db-connector" in pom
    assert "mule-file-connector" in pom
    assert "mule-http-connector" in pom
    assert "mule-maven-plugin" in pom
    assert "anypoint-exchange-v3" in pom


# ---------------------------------------------------------------------------
# Test 20: Global config generation
# ---------------------------------------------------------------------------
def test_20_global_config():
    connectors = [
        Connector(connector_type="ibm-mq:listener", name="MQ", configuration={}),
        Connector(connector_type="db:select", name="DB", configuration={}),
        Connector(connector_type="sftp:listener", name="SFTP", configuration={}),
        Connector(connector_type="wsc:consume", name="WSC", configuration={}),
    ]
    project = MigrationProject(name="test-app", project_path=".", connectors=connectors)
    gen = GlobalConfigGenerator()
    xml = gen.generate(project)
    assert "ibm-mq:config" in xml
    assert "db:config" in xml
    assert "sftp:config" in xml
    assert "wsc:config" in xml
    assert "http:listener-config" in xml
    assert "globalErrorHandler" not in xml
    assert 'name="ibmMqConfig"' in xml
    assert "<error-handler" not in xml
    assert "tls:context" in xml

    error_xml = ErrorHandlerGenerator().generate(project)
    assert 'name="globalErrorHandler"' in error_xml
    assert "<error-handler" in error_xml


# ---------------------------------------------------------------------------
# Test: ESQL parser on real file
# ---------------------------------------------------------------------------
def test_esql_parser_sample_file():
    samples_dir = Path(__file__).resolve().parents[1] / "samples"
    esql_file = samples_dir / "simple_mq" / "SimpleOrderFlow.esql"
    if not esql_file.exists():
        pytest.skip("Sample ESQL file not present")
    parser = ESQLParser()
    result = parser.parse(esql_file)
    assert result is not None
    # result may be a Transformation or list - handle both
    if hasattr(result, "esql_modules"):
        assert result is not None  # Transformation object
    else:
        assert len(result) > 0


# ---------------------------------------------------------------------------
# Test: Msgflow parser on sample
# ---------------------------------------------------------------------------
def test_msgflow_parser_sample():
    samples_dir = Path(__file__).resolve().parents[1] / "samples"
    msgflow = samples_dir / "simple_mq" / "SimpleOrderFlow.msgflow"
    if not msgflow.exists():
        pytest.skip("Sample msgflow not present")
    parser = MsgflowParser()
    flow = parser.parse(msgflow)
    assert flow is not None
    assert len(flow.nodes) >= 2
    mq_nodes = [n for n in flow.nodes if "MQ" in n.kind.value]
    assert len(mq_nodes) >= 1


# ---------------------------------------------------------------------------
# Test: Full DWL generation from ESQL AST
# ---------------------------------------------------------------------------
def test_dataweave_from_esql_ast():
    stmts = [
        ESQLStatement(kind="SET", target="OutputRoot.JSON.Data.orderId", expression="InputRoot.JSON.Data.id"),
        ESQLStatement(kind="SET", target="OutputRoot.JSON.Data.status", expression="UPPER(InputRoot.JSON.Data.status)"),
        ESQLStatement(kind="SET", target="OutputRoot.JSON.Data.region", expression="COALESCE(InputRoot.JSON.Data.region, 'DEFAULT')"),
    ]
    esql_mod = ESQLModule(name="TestModule", statements=stmts)
    transformation = Transformation(
        name="TestTransformation",
        source="TestModule",
        target="OrderOutput",
        esql_modules=[esql_mod],
    )
    project = MigrationProject(name="test", project_path=".", transformations=[transformation])
    gen = DataWeaveGenerator()
    dwl = gen.generate(project)
    assert "%dw 2.0" in dwl
    assert "output application" in dwl
    assert "payload.id" in dwl or "orderId" in dwl


def test_dataweave_declare_statement_reference_map_does_not_crash():
    transformation = Transformation(
        name="DeclareTransform",
        esql_modules=[
            ESQLModule(
                name="DeclareModule",
                statements=[
                    ESQLStatement(
                        statement_type="DECLARE",
                        target="msgCount",
                        expression="SHARED INTEGER 0",
                        variables={"InputRoot": False, "OutputRoot": False},
                    )
                ],
            )
        ],
    )
    project = MigrationProject(name="test", project_path=".", transformations=[transformation])
    dwl = DataWeaveGenerator().generate(project)
    assert "var msgCount = 0" in dwl


# ---------------------------------------------------------------------------
# Test: Report generator
# ---------------------------------------------------------------------------
def test_report_generator():
    from migration.iib.generators.report_generator import MigrationReportGenerator
    analysis = {
        "applications": 2,
        "flows": 10,
        "subflows": 3,
        "esqlModules": 15,
        "schemas": 5,
        "services": 2,
        "connectors": 4,
        "javaAssets": 1,
        "nodesByKind": {"MQInput": 3, "Compute": 10, "MQOutput": 3, "HTTPInput": 2},
        "automationPercentage": 85.0,
        "manualRemediationItems": ["JavaCompute: OrderService.java uses IBM broker API"],
        "complexityScore": "HIGH",
        "sourceFiles": 25,
    }
    gen = MigrationReportGenerator()
    html = gen.generate(analysis, migration_id="TEST-001", project_path="/test/project")
    assert "<!DOCTYPE html>" in html
    assert "IIB/ACE → Mule 4 Migration Report" in html
    assert "85.0%" in html
    assert "HIGH" in html
    assert "JavaCompute" in html
    assert "MQInput" in html


def test_validator_accepts_raml_include_tag():
    from migration.iib.agents.validator_agent import ValidatorAgent

    errors = ValidatorAgent()._validate_raml(
        "src/main/resources/api/library.raml",
        "#%RAML 1.0 Library\ntypes:\n  customerName: !include types/customerName.raml\n",
    )
    assert errors == []


def test_mule_xml_generator_creates_individual_flow_files():
    gen = MuleXMLGenerator()
    project = MigrationProject(
        name="BTM_RETAIL",
        project_path=".",
        flows=[
            Flow(name="Main_Process_Order_Flow", nodes=[Node(name="Read", kind=NodeKind.MQ_INPUT)]),
            Flow(name="Order_Item_Request_Flow", nodes=[Node(name="Read", kind=NodeKind.MQ_INPUT)]),
        ],
    )

    artifacts = gen.generate_artifacts(project)

    assert "src/main/mule/flows/Main_Process_Order_Flow.xml" in artifacts
    assert "src/main/mule/flows/Order_Item_Request_Flow.xml" in artifacts
    assert "Main_Process_Order_Flow" in artifacts["src/main/mule/flows/Main_Process_Order_Flow.xml"]
    assert "Order_Item_Request_Flow" in artifacts["src/main/mule/flows/Order_Item_Request_Flow.xml"]


def test_msgflow_parser_preserves_ids_display_names_and_catch_routes(tmp_path: Path):
    msgflow = tmp_path / "Main_Process_Order_Flow.msgflow"
    msgflow.write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
<ecore:EPackage xmlns:xmi="http://www.omg.org/XMI" xmlns:ecore="http://www.eclipse.org/emf/2002/ECore" xmlns:eflow="http://www.ibm.com/wbi/2005/eflow" xmlns:utility="http://www.ibm.com/wbi/2005/eflow_utility">
  <eClassifiers xmi:type="eflow:FCMComposite" name="FCMComposite_1">
    <composition>
      <nodes xmi:type="ComIbmMQInput.msgnode:FCMComposite_1" xmi:id="FCMComposite_1_1" queueName="BTM_RETAIL_INQ">
        <translation xmi:type="utility:ConstantString" string="Receive Retail Request"/>
      </nodes>
      <nodes xmi:type="ComIbmCompute.msgnode:FCMComposite_1" xmi:id="FCMComposite_1_2" computeExpression="esql://routine/#Main.Main">
        <translation xmi:type="utility:ConstantString" string="ProcessOrder"/>
      </nodes>
      <nodes xmi:type="ComIbmMQOutput.msgnode:FCMComposite_1" xmi:id="FCMComposite_1_3" queueName="BTM_RETAIL_UNKNOWN_ORDER_OUTQ">
        <translation xmi:type="utility:ConstantString" string="Unknown Order"/>
      </nodes>
      <nodes xmi:type="ComIbmThrow.msgnode:FCMComposite_1" xmi:id="FCMComposite_1_4">
        <translation xmi:type="utility:ConstantString" string="Throw"/>
      </nodes>
      <connections xmi:type="eflow:FCMConnection" targetNode="FCMComposite_1_2" sourceNode="FCMComposite_1_1" sourceTerminalName="OutTerminal.out" targetTerminalName="InTerminal.in"/>
      <connections xmi:type="eflow:FCMConnection" targetNode="FCMComposite_1_3" sourceNode="FCMComposite_1_1" sourceTerminalName="OutTerminal.catch" targetTerminalName="InTerminal.in"/>
    </composition>
  </eClassifiers>
</ecore:EPackage>
""",
        encoding="utf-8",
    )

    flow = MsgflowParser().parse(msgflow)

    assert flow.nodes[0].id == "FCMComposite_1_1"
    assert flow.nodes[0].name == "Receive Retail Request"
    assert len(flow.nodes) == 4
    assert not any(node.id.startswith("translation") for node in flow.nodes)
    assert flow.connections[0].source_node == "FCMComposite_1_1"
    assert flow.connections[0].target_node == "FCMComposite_1_2"
    assert flow.error_routes[0].source_terminal == "OutTerminal.catch"


def test_mule_xml_generator_splits_disconnected_input_components():
    gen = MuleXMLGenerator()
    flow = Flow(
        name="Main_Process_Order_Flow",
        nodes=[
            Node(id="in1", name="Receive Retail Request", kind=NodeKind.MQ_INPUT),
            Node(id="compute1", name="ProcessOrder", kind=NodeKind.COMPUTE),
            Node(id="out1", name="Order Item Request", kind=NodeKind.MQ_OUTPUT),
            Node(id="in2", name="Order Item Response", kind=NodeKind.MQ_INPUT),
            Node(id="out2", name="Send Retail Response", kind=NodeKind.MQ_OUTPUT),
        ],
        connections=[
            Connection(source_node="in1", target_node="compute1", source_terminal="OutTerminal.out"),
            Connection(source_node="compute1", target_node="out1", source_terminal="OutTerminal.out"),
            Connection(source_node="in2", target_node="out2", source_terminal="OutTerminal.out"),
        ],
    )
    project = MigrationProject(name="BTM_RETAIL", project_path=".", flows=[flow])

    artifacts = gen.generate_artifacts(project)
    xml = artifacts["src/main/mule/flows/Main_Process_Order_Flow.xml"]

    assert xml.count("<flow ") == 2
    assert 'name="Main_Process_Order_Flow__Receive_Retail_Request"' in xml
    assert 'name="Main_Process_Order_Flow__Order_Item_Response"' in xml
    assert "Receive Retail Request" in xml
    assert "Order Item Response" in xml


def test_mule_xml_generator_preserves_independent_fanout_with_scatter_gather():
    gen = MuleXMLGenerator()
    flow = Flow(
        name="Main_Process_Order_Flow",
        nodes=[
            Node(id="in1", name="Receive Retail Request", kind=NodeKind.MQ_INPUT),
            Node(id="compute1", name="ProcessOrder", kind=NodeKind.COMPUTE),
            Node(id="out1", name="Order Item Request", kind=NodeKind.MQ_OUTPUT),
            Node(id="out2", name="Stock Check Request", kind=NodeKind.MQ_OUTPUT),
            Node(id="out3", name="Purchase Item Request", kind=NodeKind.MQ_OUTPUT),
        ],
        connections=[
            Connection(source_node="in1", target_node="compute1", source_terminal="OutTerminal.out"),
            Connection(source_node="compute1", target_node="out1", source_terminal="OutTerminal.out"),
            Connection(source_node="compute1", target_node="out2", source_terminal="OutTerminal.out1"),
            Connection(source_node="compute1", target_node="out3", source_terminal="OutTerminal.out2"),
        ],
    )
    project = MigrationProject(name="BTM_RETAIL", project_path=".", flows=[flow])

    xml = gen.generate_artifacts(project)["src/main/mule/flows/Main_Process_Order_Flow.xml"]

    assert '<scatter-gather doc:name="Fan out from ProcessOrder">' in xml
    assert "IIB terminal OutTerminal.out1 rendered as parallel route" in xml
    assert "Stock Check Request" in xml
    assert "Purchase Item Request" in xml


def test_mule_xml_generator_does_not_duplicate_rejoined_nodes_or_error_targets():
    gen = MuleXMLGenerator()
    flow = Flow(
        name="Main_Process_Order_Flow",
        nodes=[
            Node(id="in1", name="Receive Retail Request", kind=NodeKind.MQ_INPUT),
            Node(id="compute1", name="ProcessOrder", kind=NodeKind.COMPUTE),
            Node(id="request1", name="Order Item Request", kind=NodeKind.MQ_OUTPUT),
            Node(id="response1", name="Order Item Response", kind=NodeKind.MQ_INPUT),
            Node(id="response2", name="Stock Check Response", kind=NodeKind.MQ_INPUT),
            Node(id="send", name="Send Retail Response", kind=NodeKind.MQ_OUTPUT),
            Node(id="unknown", name="Unknown Order", kind=NodeKind.MQ_OUTPUT),
        ],
        connections=[
            Connection(source_node="in1", target_node="compute1", source_terminal="OutTerminal.out"),
            Connection(source_node="compute1", target_node="request1", source_terminal="OutTerminal.out"),
            Connection(source_node="in1", target_node="unknown", source_terminal="OutTerminal.catch"),
            Connection(source_node="response1", target_node="send", source_terminal="OutTerminal.out"),
            Connection(source_node="response2", target_node="send", source_terminal="OutTerminal.out"),
        ],
        error_routes=[
            Connection(source_node="in1", target_node="unknown", source_terminal="OutTerminal.catch"),
        ],
    )
    project = MigrationProject(name="BTM_RETAIL", project_path=".", flows=[flow])

    xml = gen.generate_artifacts(project)["src/main/mule/flows/Main_Process_Order_Flow.xml"]
    assert xml.count("<flow ") == 3
    assert 'name="Main_Process_Order_Flow__Order_Item_Response"' in xml
    assert 'name="Main_Process_Order_Flow__Stock_Check_Response"' in xml
    assert xml.count('doc:name="Send Retail Response"') == 2
    assert xml.count('doc:name="Unknown Order"') == 1


def test_mule_xml_generator_does_not_stringify_error_route_connection():
    gen = MuleXMLGenerator()
    flow = Flow(
        name="Main_Process_Order_Flow",
        nodes=[
            Node(id="in1", name="Receive Retail Request", kind=NodeKind.MQ_INPUT),
            Node(id="unknown", name="Unknown Order", kind=NodeKind.MQ_OUTPUT, configuration={"queueName": "UNKNOWN.Q"}),
        ],
        connections=[
            Connection(source_node="in1", target_node="unknown", source_terminal="OutTerminal.catch"),
        ],
        error_routes=[
            Connection(source_node="in1", target_node="unknown", source_terminal="OutTerminal.catch"),
        ],
    )
    project = MigrationProject(name="BTM_RETAIL", project_path=".", flows=[flow])

    xml = gen.generate_artifacts(project)["src/main/mule/flows/Main_Process_Order_Flow.xml"]

    assert "source_node__" not in xml
    assert "Unknown Order" in xml


def test_generator_agent_reports_cross_flow_transport_links():
    from migration.iib.agents.generator_agent import GeneratorAgent

    project = MigrationProject(
        name="BTM_RETAIL",
        project_path=".",
        flows=[
            Flow(
                name="ProducerFlow",
                nodes=[Node(id="out1", name="Order Item Request", kind=NodeKind.MQ_OUTPUT, configuration={"queueName": "ORDER.ITEM.IN"})],
            ),
            Flow(
                name="ConsumerFlow",
                nodes=[Node(id="in1", name="Read Order Item", kind=NodeKind.MQ_INPUT, configuration={"queueName": "ORDER.ITEM.IN"})],
            ),
        ],
    )

    report = GeneratorAgent()._transport_linkage_report(project)

    assert "`ORDER.ITEM.IN`" in report
    assert "ProducerFlow / Order Item Request" in report
    assert "ConsumerFlow / Read Order Item" in report
    assert "linked" in report


def test_global_config_declares_secure_properties_namespace():
    import xml.etree.ElementTree as ET
    from migration.iib.generators.global_config_generator import GlobalConfigGenerator

    xml = GlobalConfigGenerator().generate(MigrationProject(name="test", project_path="."))
    ET.fromstring(xml)
