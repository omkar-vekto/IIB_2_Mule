"""Mule 4 global-config.xml generator.

Generates shared Mule configuration elements: config-properties, secure properties,
TLS context, connector configs, and ObjectStore config.
"""
from __future__ import annotations

from migration.iib.generators.mule_names import MuleNames
from migration.iib.ir.iib_ir_models import MigrationProject


_NS = {
    "xmlns": "http://www.mulesoft.org/schema/mule/core",
    "xmlns:doc": "http://www.mulesoft.org/schema/mule/documentation",
    "xmlns:http": "http://www.mulesoft.org/schema/mule/http",
    "xmlns:ibm-mq": "http://www.mulesoft.org/schema/mule/ibm-mq",
    "xmlns:jms": "http://www.mulesoft.org/schema/mule/jms",
    "xmlns:db": "http://www.mulesoft.org/schema/mule/db",
    "xmlns:file": "http://www.mulesoft.org/schema/mule/file",
    "xmlns:sftp": "http://www.mulesoft.org/schema/mule/sftp",
    "xmlns:wsc": "http://www.mulesoft.org/schema/mule/wsc",
    "xmlns:apikit-soap": "http://www.mulesoft.org/schema/mule/apikit-soap",
    "xmlns:vm": "http://www.mulesoft.org/schema/mule/vm",
    "xmlns:os": "http://www.mulesoft.org/schema/mule/os",
    "xmlns:tls": "http://www.mulesoft.org/schema/mule/tls",
    "xmlns:secure-properties": "http://www.mulesoft.org/schema/mule/secure-properties",
    "xmlns:xsi": "http://www.w3.org/2001/XMLSchema-instance",
}


class GlobalConfigGenerator:
    def generate(self, project: MigrationProject) -> str:
        names = MuleNames(project)
        connector_types = {c.connector_type.split(":")[0] for c in project.connectors}
        has_mq = any(ct in ("ibm-mq", "MQInput", "MQOutput", "MQGet") for ct in connector_types)
        has_jms = any(ct == "jms" for ct in connector_types)
        has_db = any(ct in ("db", "Database") for ct in connector_types)
        has_file = any(ct in ("file", "FileInput", "FileOutput") for ct in connector_types)
        has_sftp = any(ct in ("sftp", "SFTPInput", "SFTPOutput") for ct in connector_types)
        has_soap = any(ct in ("wsc", "SOAPRequest", "apikit-soap", "SOAPInput") for ct in connector_types)
        has_vm = any(ct in ("vm", "CallableInput", "CallableReply") for ct in connector_types)

        ns_attrs = " ".join(f'{k}="{v}"' for k, v in _NS.items())
        lines: list[str] = [
            '<?xml version="1.0" encoding="UTF-8"?>',
            f"<mule {ns_attrs}>",
            "",
            "  <!-- ============================================================ -->",
            "  <!-- Configuration Properties                                     -->",
            "  <!-- ============================================================ -->",
            '  <configuration-properties file="${env}.yaml" doc:name="Config Properties"/>',
            '  <configuration-properties file="application.yaml" doc:name="App Config"/>',
            "",
        ]

        # Secure properties
        lines += [
            "  <!-- Secure Properties -->",
            f'  <secure-properties:config name="{names.secure_config}" file="${{env}}-secure.yaml"',
            '    key="${secure.key}" doc:name="Secure Config">',
            "    <secure-properties:encrypt algorithm=\"AES\" mode=\"CBC\"/>",
            "  </secure-properties:config>",
            "",
        ]

        # TLS Context
        lines += [
            "  <!-- TLS Context -->",
            f'  <tls:context name="{names.tls_context}" doc:name="TLS Context">',
            '    <tls:trust-store path="${tls.truststore.path}" password="${tls.truststore.password}"',
            '      type="JKS" insecure="${tls.insecure:false}"/>',
            "  </tls:context>",
            "",
        ]

        # HTTP Listener
        lines += [
            "  <!-- HTTP Listener Config -->",
            f'  <http:listener-config name="{names.http_listener_config}" doc:name="HTTP Listener Config">',
            '    <http:listener-connection host="${http.listener.host:0.0.0.0}"',
            '      port="${http.listener.port:8081}"',
            f'      tlsContext="{names.tls_context}"',
            '      protocol="${http.listener.protocol:HTTP}"/>',
            "  </http:listener-config>",
            "",
            "  <!-- HTTP Request Config -->",
            f'  <http:request-config name="{names.http_request_config}" doc:name="HTTP Request Config"',
            '    responseTimeout="${http.request.timeout:30000}">',
            '    <http:request-connection host="${http.request.host}"',
            '      port="${http.request.port:443}"',
            '      protocol="${http.request.protocol:HTTPS}"',
            f'      tlsContext="{names.tls_context}"/>',
            "  </http:request-config>",
            "",
        ]

        # IBM MQ
        if has_mq:
            lines += [
                "  <!-- IBM MQ Config -->",
                f'  <ibm-mq:config name="{names.ibm_mq_config}" doc:name="IBM MQ Config">',
                '    <ibm-mq:connection queueManager="${ibmmq.queueManager}"',
                '      connectionMode="CLIENT"',
                '      host="${ibmmq.host}"',
                '      port="${ibmmq.port:1414}"',
                '      channel="${ibmmq.channel}"',
                '      username="${ibmmq.username:#{null}}"',
                '      password="${ibmmq.password:#{null}}"/>',
                "  </ibm-mq:config>",
                "",
            ]

        # JMS
        if has_jms:
            lines += [
                "  <!-- JMS Config -->",
                f'  <jms:config name="{names.jms_config}" doc:name="JMS Config">',
                '    <jms:active-mq-connection username="${jms.username:#{null}}"',
                '      password="${jms.password:#{null}}"',
                '      brokerUrl="${jms.brokerUrl:tcp://localhost:61616}"/>',
                "  </jms:config>",
                "",
            ]

        # Database
        if has_db:
            lines += [
                "  <!-- Database Config -->",
                f'  <db:config name="{names.db_config}" doc:name="DB Config">',
                '    <db:generic-connection url="${db.url}"',
                '      driverClassName="${db.driver}"',
                '      user="${db.username}"',
                '      password="${db.password}"/>',
                "  </db:config>",
                "",
            ]

        # File
        if has_file:
            lines += [
                "  <!-- File Config -->",
                f'  <file:config name="{names.file_config}" doc:name="File Config">',
                '    <file:connection workingDir="${file.workingDir:.}"/>',
                "  </file:config>",
                "",
            ]

        # SFTP
        if has_sftp:
            lines += [
                "  <!-- SFTP Config -->",
                f'  <sftp:config name="{names.sftp_config}" doc:name="SFTP Config">',
                '    <sftp:connection host="${sftp.host}"',
                '      port="${sftp.port:22}"',
                '      username="${sftp.username}"',
                '      password="${sftp.password}"',
                '      workingDir="${sftp.workingDir:.}"/>',
                "  </sftp:config>",
                "",
            ]

        # SOAP WSC + APIKit
        if has_soap:
            lines += [
                "  <!-- Web Service Consumer Config -->",
                f'  <wsc:config name="{names.wsc_config}" doc:name="WSC Config">',
                '    <wsc:connection wsdlLocation="${wsc.wsdlUrl}"',
                '      service="${wsc.serviceName}"',
                '      port="${wsc.portName}"',
                '      address="${wsc.endpointUrl}"/>',
                "  </wsc:config>",
                "",
                "  <!-- SOAP APIKit Config -->",
                f'  <apikit-soap:config name="{names.soapkit_config}"',
                '    wsdlLocation="api/wsdl/service.wsdl"',
                '    service="${soap.serviceName:Service}"',
                '    port="${soap.portName:Port}"',
                '    doc:name="SOAP APIKit Config"/>',
                "",
            ]

        # VM
        if has_vm:
            lines += [
                "  <!-- VM Config (Callable Flows) -->",
                f'  <vm:config name="{names.vm_config}" doc:name="VM Config">',
                "    <vm:queues>",
                '      <vm:queue queueName="callableQueue" queueType="TRANSIENT"/>',
                "    </vm:queues>",
                "  </vm:config>",
                "",
            ]

        # ObjectStore
        lines += [
            "  <!-- ObjectStore Config -->",
            f'  <os:config name="{names.os_config}" doc:name="ObjectStore Config"/>',
            "",
        ]

        lines += ["</mule>", ""]
        return "\n".join(lines)
