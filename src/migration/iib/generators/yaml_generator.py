from __future__ import annotations

from migration.iib.ir.iib_ir_models import MigrationProject


class YAMLGenerator:
    def generate(self, project: MigrationProject) -> str:
        lines = [
            "http:",
            "  host: 0.0.0.0",
            "  port: \"8081\"",
            "  request:",
            "    protocol: HTTPS",
            "    host: replace-me",
            "    port: \"443\"",
            "mq:",
            "  host: \"${secure::mq.host}\"",
            "  port: \"${secure::mq.port}\"",
            "  queueManager: \"${secure::mq.queueManager}\"",
            "  channel: \"${secure::mq.channel}\"",
            "  username: \"${secure::mq.username}\"",
            "jms:",
            "  brokerUrl: \"${secure::jms.brokerUrl}\"",
            "  username: \"${secure::jms.username}\"",
            "file:",
            "  inputDir: \"${secure::file.inputDir}\"",
            "  outputDir: \"${secure::file.outputDir}\"",
            "sftp:",
            "  host: \"${secure::sftp.host}\"",
            "  port: \"${secure::sftp.port}\"",
            "  username: \"${secure::sftp.username}\"",
            "db:",
            "  url: \"${secure::db.url}\"",
            "  driver: \"${secure::db.driver}\"",
            "  username: \"${secure::db.username}\"",
            "tls:",
            "  truststore:",
            "    path: truststore.jks",
            "migration:",
            f"  sourceProject: \"{project.name}\"",
            "  sourceTechnology: IIB",
            "  targetTechnology: Mule4",
        ]
        for connector in project.connectors:
            if connector.connector_type.startswith("ibm-mq"):
                key = connector.name.replace(" ", ".").lower()
                destination = connector.properties.get("queueName") or connector.properties.get("queue") or ""
                lines.extend([f"{key}:", f"  queue: \"{destination}\""])
        if project.properties:
            lines.append("sourceProperties:")
            for key, value in sorted(project.properties.items()):
                safe_key = str(key).replace("\\", ".").replace("/", ".")
                lines.append(f"  {safe_key}: \"{value}\"")
        return "\n".join(lines) + "\n"
