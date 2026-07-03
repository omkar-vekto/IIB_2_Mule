from __future__ import annotations

import json
import os
from pathlib import Path

import yaml

from migration.iib.ir.iib_ir_models import MigrationProject


class MuleProjectScaffolder:
    required_directories = [
        "src/main/mule/flows",
        "src/main/resources/api/types",
        "src/main/resources/api/examples",
        "src/main/resources/api/wsdl",
        "src/main/resources/dwl",
        "src/main/resources/schemas",
        "src/main/java",
        "src/test/munit",
        "logs",
    ]

    def scaffold(self, output_path: Path, project: MigrationProject) -> dict[str, str]:
        for directory in self.required_directories:
            (output_path / directory).mkdir(parents=True, exist_ok=True)
        files = {
            "mule-artifact.json": self._mule_artifact(),
            "src/main/resources/dev.yaml": self._environment_yaml("dev"),
            "src/main/resources/qa.yaml": self._environment_yaml("qa"),
            "src/main/resources/prod.yaml": self._environment_yaml("prod"),
            "src/main/resources/secure-dev.yaml": self._secure_yaml(),
            "src/main/resources/secure-qa.yaml": self._secure_yaml(),
            "src/main/resources/secure-prod.yaml": self._secure_yaml(),
            "src/main/resources/log4j2.xml": self._log4j2(project),
            "src/test/munit/.gitkeep": "",
        }
        for relative_path, content in files.items():
            path = output_path / relative_path
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        return files

    def _mule_artifact(self, configs: list[str] | None = None) -> str:
        return json.dumps(
            {
                "minMuleVersion": os.getenv("DEFAULT_MULE_VERSION", "4.9.0"),
                "secureProperties": ["secure.properties.key"],
                "configs": configs or ["global-config.xml"],
            },
            indent=2,
        ) + "\n"

    def mule_artifact_for_configs(self, configs: list[str]) -> str:
        return self._mule_artifact(configs)

    def _environment_yaml(self, environment: str) -> str:
        data = {
            "mule": {"env": environment},
            "http": {"host": "0.0.0.0", "port": "8081", "request": {"protocol": "HTTPS", "host": "replace-me", "port": "443"}},
            "mq": {"host": "replace-me", "port": "1414", "queueManager": "replace-me", "channel": "replace-me", "username": "replace-me"},
            "jms": {"brokerUrl": "tcp://replace-me:61616", "username": "replace-me"},
            "db": {"url": "jdbc:replace-me", "driver": "replace-me", "username": "replace-me"},
            "sftp": {"host": "replace-me", "port": "22", "username": "replace-me"},
            "tls": {"truststore": {"path": "truststore.jks"}},
            "soap": {"port": "replace-me"},
        }
        return yaml.safe_dump(data, sort_keys=False)

    def _secure_yaml(self) -> str:
        data = {
            "mq": {"password": "replace-me"},
            "jms": {"password": "replace-me"},
            "db": {"password": "replace-me"},
            "sftp": {"password": "replace-me"},
            "tls": {"truststore": {"password": "replace-me"}},
        }
        return yaml.safe_dump(data, sort_keys=False)

    def _log4j2(self, project: MigrationProject) -> str:
        return f"""<?xml version="1.0" encoding="UTF-8"?>
<Configuration status="WARN" name="{project.name}">
  <Appenders>
    <Console name="Console" target="SYSTEM_OUT">
      <PatternLayout pattern="%d %-5p [%t] %c - %m%n"/>
    </Console>
  </Appenders>
  <Loggers>
    <AsyncRoot level="${{sys:log.level:-INFO}}">
      <AppenderRef ref="Console"/>
    </AsyncRoot>
  </Loggers>
</Configuration>
"""
