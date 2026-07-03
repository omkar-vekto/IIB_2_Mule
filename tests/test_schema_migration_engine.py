"""Enterprise Schema & API Migration Engine tests."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))

from migration.iib.engines.migration_context import MigrationContext
from migration.iib.ir.iib_ir_builder import IIBIRBuilder
from migration.iib.ir.iib_ir_models import Flow, MigrationProject, Node, NodeKind, Schema, Service, ServiceOperation
from migration.iib.knowledge.adapters.schema_adapter import wsdl_knowledge_from_yaml, xsd_knowledge_from_yaml
from migration.iib.knowledge.loader import KnowledgeLoader
from migration.iib.knowledge.models.base import ArtifactType
from migration.iib.knowledge.registry import KnowledgeRegistry
from migration.iib.knowledge.schema_registry import SchemaKnowledgeRegistry
from migration.iib.parsers.wsdl_parser import WSDLParser
from migration.iib.parsers.xsd_parser import XSDParser
from migration.iib.schema.dfdl_mrm_classifier import DfdlMrmClassifier
from migration.iib.schema.raml_engine import RamlGenerationEngine
from migration.iib.schema.schema_analyzer import SchemaAnalyzer
from migration.iib.schema.schema_migration_engine import SchemaMigrationEngine, build_schema_migration
from migration.iib.schema.schema_plan_enricher import enrich_schema_conversion_plan
from migration.iib.schema.wsdl_api_engine import WsdlApiEngine
from migration.iib.knowledge.models.conversion_plan import ConversionPlan


ORDER_XSD = """<?xml version="1.0" encoding="UTF-8"?>
<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema"
           targetNamespace="http://example.com/order"
           xmlns:tns="http://example.com/order"
           elementFormDefault="qualified">
  <xs:import namespace="http://example.com/common" schemaLocation="common.xsd"/>
  <xs:simpleType name="OrderStatus">
    <xs:restriction base="xs:string">
      <xs:enumeration value="NEW"/>
      <xs:enumeration value="SHIPPED"/>
    </xs:restriction>
  </xs:simpleType>
  <xs:complexType name="Order">
    <xs:sequence>
      <xs:element name="orderId" type="xs:string" minOccurs="1"/>
      <xs:element name="status" type="tns:OrderStatus"/>
      <xs:element name="items" type="tns:LineItem" maxOccurs="unbounded"/>
    </xs:sequence>
    <xs:attribute name="priority" type="xs:string" use="optional"/>
  </xs:complexType>
  <xs:complexType name="LineItem">
    <xs:sequence>
      <xs:element name="sku" type="xs:string"/>
      <xs:element name="qty" type="xs:integer"/>
    </xs:sequence>
  </xs:complexType>
  <xs:element name="OrderRequest" type="tns:Order"/>
</xs:schema>
"""

RECURSIVE_XSD = """<?xml version="1.0" encoding="UTF-8"?>
<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema"
           xmlns:tns="http://example.com/tree"
           targetNamespace="http://example.com/tree">
  <xs:complexType name="Node">
    <xs:sequence>
      <xs:element name="value" type="xs:string"/>
      <xs:element name="child" type="tns:Node" minOccurs="0"/>
    </xs:sequence>
  </xs:complexType>
</xs:schema>
"""

SAMPLE_WSDL = """<?xml version="1.0" encoding="UTF-8"?>
<definitions xmlns="http://schemas.xmlsoap.org/wsdl/"
             xmlns:soap="http://schemas.xmlsoap.org/wsdl/soap/"
             xmlns:tns="http://example.com/order"
             xmlns:xsd="http://www.w3.org/2001/XMLSchema"
             targetNamespace="http://example.com/order"
             name="OrderService">
  <types>
    <xsd:schema targetNamespace="http://example.com/order">
      <xsd:element name="OrderRequest" type="xsd:string"/>
    </xsd:schema>
  </types>
  <message name="SubmitOrderRequest">
    <part name="body" element="tns:OrderRequest"/>
  </message>
  <message name="SubmitOrderResponse">
    <part name="body" element="tns:OrderRequest"/>
  </message>
  <portType name="OrderPortType">
    <operation name="SubmitOrder">
      <input message="tns:SubmitOrderRequest"/>
      <output message="tns:SubmitOrderResponse"/>
      <fault name="OrderFault" message="tns:SubmitOrderResponse"/>
    </operation>
  </portType>
  <binding name="OrderBinding" type="tns:OrderPortType">
    <soap:binding style="document" transport="http://schemas.xmlsoap.org/soap/http"/>
    <operation name="SubmitOrder">
      <soap:operation soapAction="http://example.com/order/SubmitOrder"/>
      <input><soap:body use="literal"/></input>
      <output><soap:body use="literal"/></output>
    </operation>
  </binding>
  <service name="OrderService">
    <port name="OrderPort" binding="tns:OrderBinding">
      <soap:address location="http://localhost:7800/order"/>
    </port>
  </service>
</definitions>
"""


@pytest.fixture
def registry() -> SchemaKnowledgeRegistry:
    return KnowledgeLoader().schema_knowledge


@pytest.fixture
def order_project(tmp_path: Path) -> MigrationProject:
    xsd_path = tmp_path / "Order.xsd"
    xsd_path.write_text(ORDER_XSD, encoding="utf-8")
    wsdl_path = tmp_path / "OrderService.wsdl"
    wsdl_path.write_text(SAMPLE_WSDL, encoding="utf-8")
    schemas = XSDParser().parse(xsd_path)
    services = WSDLParser().parse(wsdl_path)
    return MigrationProject(
        name="OrderApp",
        project_path=str(tmp_path),
        schemas=schemas,
        services=services,
        source_files=[str(xsd_path), str(wsdl_path)],
    )


def test_xsd_knowledge_from_yaml() -> None:
    entry = xsd_knowledge_from_yaml({"pattern": "sequence", "raml_strategy": "object_properties", "confidence": 0.95})
    assert entry.artifact_type == ArtifactType.XSD
    assert entry.raml_strategy == "object_properties"


def test_wsdl_knowledge_from_yaml() -> None:
    entry = wsdl_knowledge_from_yaml(
        {"iib_node": "SOAPInput", "mule_connector": "apikit-soap", "processor": "apikit-soap:router", "confidence": 0.9}
    )
    assert entry.mule_connector == "apikit-soap"
    assert entry.processor == "apikit-soap:router"


def test_registry_type_mapping(registry: SchemaKnowledgeRegistry) -> None:
    assert registry.type_mapping("xs:integer") == "integer"
    assert registry.wsdl_pattern("SOAPInput") is not None


def test_xsd_parser_complex_types(tmp_path: Path) -> None:
    path = tmp_path / "Order.xsd"
    path.write_text(ORDER_XSD, encoding="utf-8")
    schemas = XSDParser().parse(path)
    names = {schema.name for schema in schemas}
    assert "Order" in names
    assert "OrderStatus" in names
    order = next(s for s in schemas if s.name == "Order")
    field_names = {field.name for field in order.fields}
    assert "orderId" in field_names
    assert "items" in field_names


def test_schema_analyzer_detects_namespace_and_import(order_project: MigrationProject, registry: SchemaKnowledgeRegistry) -> None:
    analyses, _ = SchemaAnalyzer(registry).analyze_project(order_project)
    assert analyses
    doc = analyses[0]
    assert doc.target_namespace == "http://example.com/order"
    assert doc.imports
    assert any(t.name == "Order" for t in doc.types)


def test_schema_analyzer_recursive_type(tmp_path: Path, registry: SchemaKnowledgeRegistry) -> None:
    path = tmp_path / "Tree.xsd"
    path.write_text(RECURSIVE_XSD, encoding="utf-8")
    project = MigrationProject(
        name="TreeApp",
        project_path=str(tmp_path),
        schemas=XSDParser().parse(path),
    )
    analyses, _ = SchemaAnalyzer(registry).analyze_project(project)
    node_type = next(t for t in analyses[0].types if t.name == "Node")
    assert node_type.is_recursive


def test_raml_generation(order_project: MigrationProject, registry: SchemaKnowledgeRegistry) -> None:
    analyses, _ = SchemaAnalyzer(registry).analyze_project(order_project)
    artifacts = RamlGenerationEngine(registry).generate(analyses, project_name="OrderApp")
    assert "src/main/resources/api/library.raml" in artifacts
    assert "src/main/resources/api/api.raml" in artifacts
    assert any("Order.raml" in key for key in artifacts)
    assert "enum:" in artifacts[[k for k in artifacts if "OrderStatus" in k][0]]


def test_wsdl_analysis(order_project: MigrationProject, registry: SchemaKnowledgeRegistry) -> None:
    _, wsdls = SchemaAnalyzer(registry).analyze_project(order_project)
    assert wsdls
    wsdl = wsdls[0]
    assert wsdl.operations
    assert wsdl.operations[0].name == "SubmitOrder"
    assert wsdl.operations[0].soap_action


def test_wsdl_provider_plan(order_project: MigrationProject, registry: SchemaKnowledgeRegistry) -> None:
    _, wsdls = SchemaAnalyzer(registry).analyze_project(order_project)
    plan = WsdlApiEngine(registry).build_provider_plan(wsdls[0])
    assert plan.source_artifact_type == ArtifactType.WSDL
    assert plan.global_configurations
    assert plan.processors[0].processor_type == "apikit-soap:router"
    assert plan.metadata["service_role"] == "provider"


def test_wsdl_consumer_plan(order_project: MigrationProject, registry: SchemaKnowledgeRegistry) -> None:
    _, wsdls = SchemaAnalyzer(registry).analyze_project(order_project)
    plan = WsdlApiEngine(registry).build_consumer_plan(wsdls[0])
    assert any(proc.processor_type == "wsc:consume" for proc in plan.processors)


def test_schema_migration_engine(order_project: MigrationProject) -> None:
    result = SchemaMigrationEngine().migrate(order_project)
    assert result.schema_analyses
    assert result.wsdl_analyses
    assert result.raml_artifacts
    assert result.schema_plans
    assert result.wsdl_plans
    assert result.confidence > 0


def test_build_schema_migration_stores_metadata(order_project: MigrationProject) -> None:
    build_schema_migration(order_project)
    assert "schema_migration" in order_project.metadata
    assert order_project.metadata["schema_migration"]["raml_artifacts"]


def test_dfdl_mrm_classifier() -> None:
    project = MigrationProject(
        name="BinaryApp",
        project_path=".",
        source_files=["formats/Order.dfdl"],
    )
    items = DfdlMrmClassifier().classify_project(project)
    assert items
    assert items[0].format_type == "DFDL"
    assert items[0].requires_manual_review


def test_conversion_plan_enrichment(order_project: MigrationProject) -> None:
    build_schema_migration(order_project)
    node = Node(
        id="soap-in",
        name="SOAP Input",
        kind=NodeKind.SOAP_INPUT,
        configuration={"wsdlFile": "OrderService.wsdl"},
    )
    plan = ConversionPlan.empty("SOAPInput", ArtifactType.PALETTE)
    context = MigrationContext(project=order_project, registry=KnowledgeRegistry())
    enriched = enrich_schema_conversion_plan(plan, node, context)
    assert enriched.metadata.get("wsdl_file") == "OrderService.wsdl"
    assert enriched.metadata.get("soap_role") == "provider"
    assert enriched.metadata.get("generated_raml")


def test_ir_builder_integration(tmp_path: Path) -> None:
    xsd_path = tmp_path / "Order.xsd"
    xsd_path.write_text(ORDER_XSD, encoding="utf-8")
    wsdl_path = tmp_path / "OrderService.wsdl"
    wsdl_path.write_text(SAMPLE_WSDL, encoding="utf-8")
    project = IIBIRBuilder().build(tmp_path)
    assert project.schemas
    assert project.services
    assert "schema_migration" in project.metadata


def test_knowledge_registry_xsd_entry() -> None:
    entry = KnowledgeRegistry().get("sequence", ArtifactType.XSD)
    assert entry is not None
    assert entry.artifact_type == ArtifactType.XSD


def test_knowledge_registry_wsdl_entry() -> None:
    entry = KnowledgeRegistry().get("SOAPInput", ArtifactType.WSDL)
    assert entry is not None
    assert entry.mule_connector == "apikit-soap"
