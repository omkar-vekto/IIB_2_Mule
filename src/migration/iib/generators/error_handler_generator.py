"""Mule 4 reusable error handler generator."""
from __future__ import annotations

from migration.iib.generators.mule_names import MuleNames
from migration.iib.ir.iib_ir_models import MigrationProject


_NS = {
    "xmlns": "http://www.mulesoft.org/schema/mule/core",
    "xmlns:doc": "http://www.mulesoft.org/schema/mule/documentation",
    "xmlns:xsi": "http://www.w3.org/2001/XMLSchema-instance",
}


class ErrorHandlerGenerator:
    def generate(self, project: MigrationProject) -> str:
        names = MuleNames(project)
        ns_attrs = " ".join(f'{key}="{value}"' for key, value in _NS.items())
        lines = [
            '<?xml version="1.0" encoding="UTF-8"?>',
            f"<mule {ns_attrs}>",
            "",
            "  <!-- ============================================================ -->",
            "  <!-- Global Error Handler                                         -->",
            "  <!-- ============================================================ -->",
            f'  <error-handler name="{names.global_error_handler}" doc:name="Global Error Handler">',
            "    <!-- HTTP connectivity errors - retry -->",
            '    <on-error-continue type="HTTP:CONNECTIVITY, HTTP:TIMEOUT" enableNotifications="true" logException="true">',
            '      <logger level="WARN" message="#[\'HTTP error: \' ++ error.description]" doc:name="Log HTTP Error"/>',
            "    </on-error-continue>",
            "",
            "    <!-- IBM MQ errors -->",
            '    <on-error-continue type="IBM-MQ:CONNECTIVITY, IBM-MQ:CONSUMING" enableNotifications="true">',
            '      <logger level="ERROR" message="#[\'MQ error: \' ++ error.description]" doc:name="Log MQ Error"/>',
            "    </on-error-continue>",
            "",
            "    <!-- DB errors -->",
            '    <on-error-continue type="DB:QUERY_EXECUTION, DB:CONNECTIVITY" enableNotifications="true">',
            '      <logger level="ERROR" message="#[\'DB error: \' ++ error.description]" doc:name="Log DB Error"/>',
            "    </on-error-continue>",
            "",
            "    <!-- Application validation errors -->",
            '    <on-error-continue type="APP:VALIDATION_ERROR">',
            '      <logger level="WARN" message="#[\'Validation: \' ++ error.description]" doc:name="Log Validation"/>',
            '      <set-payload value="#[output application/json --- {error: error.description, type: error.errorType.identifier}]"/>',
            "    </on-error-continue>",
            "",
            "    <!-- Catch-all -->",
            '    <on-error-propagate type="ANY" enableNotifications="true" logException="true">',
            '      <logger level="ERROR" message="#[\'Unhandled error in \' ++ flow.name ++ \': \' ++ error.description]" doc:name="Log Unhandled Error"/>',
            "    </on-error-propagate>",
            "  </error-handler>",
            "",
            "</mule>",
            "",
        ]
        return "\n".join(lines)
