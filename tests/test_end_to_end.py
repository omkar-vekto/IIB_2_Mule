from __future__ import annotations

import asyncio
from pathlib import Path

from main import migrate


def test_end_to_end_migration(tmp_path: Path) -> None:
    iib_project = tmp_path / "iib"
    output = tmp_path / "mule-project"
    iib_project.mkdir()
    (iib_project / "Order.msgflow").write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
<ecore:EPackage xmlns:ecore="http://www.eclipse.org/emf/2002/Ecore" xmlns:xmi="http://www.omg.org/XMI" name="OrderFlow">
  <nodes xmi:type="ComIbmMQInputNode" xmi:id="in1" name="ReadOrder" queueName="ORDER.IN"/>
  <nodes xmi:type="ComIbmComputeNode" xmi:id="compute1" name="BuildOrder"/>
  <nodes xmi:type="ComIbmMQOutputNode" xmi:id="out1" name="WriteOrder" queueName="ORDER.OUT"/>
  <connections sourceNode="in1" targetNode="compute1" sourceTerminalName="out" targetTerminalName="in"/>
  <connections sourceNode="compute1" targetNode="out1" sourceTerminalName="out" targetTerminalName="in"/>
</ecore:EPackage>
""",
        encoding="utf-8",
    )
    (iib_project / "BuildOrder.esql").write_text(
        """CREATE COMPUTE MODULE BuildOrder
CREATE FUNCTION Main() RETURNS BOOLEAN
BEGIN
  SET OutputRoot.JSON.Data.orderId = InputRoot.JSON.Data.id;
  RETURN TRUE;
END;
END MODULE;
""",
        encoding="utf-8",
    )
    result = asyncio.run(migrate(iib_project, output))
    assert result["status"] in ("completed", "completed_with_errors")
    assert (output / "pom.xml").exists()
    assert (output / "mule-artifact.json").exists()
    assert (output / "src/main/mule/global-config.xml").exists()
    flow_files = list((output / "src/main/mule/flows").glob("*.xml"))
    assert flow_files
    assert (output / "src/main/resources/api/api.raml").exists()
    assert (output / "src/main/resources/dev.yaml").exists()
    assert any("ibm-mq:listener" in path.read_text(encoding="utf-8") for path in flow_files)
    assert (output / "src/main/resources/dwl/BuildOrder.dwl").exists()
    assert "orderId" in (output / "src/main/resources/dwl/BuildOrder.dwl").read_text(encoding="utf-8")
    flow_xml = flow_files[0].read_text(encoding="utf-8")
    assert "classpath:dwl/BuildOrder.dwl" in flow_xml
