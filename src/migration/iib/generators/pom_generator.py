"""Maven POM generator using knowledge base connector catalog."""
from __future__ import annotations

import os
from migration.iib.ir.iib_ir_models import Connector, MigrationProject
from migration.iib.knowledge.loader import KnowledgeLoader


class PomGenerator:
    MULE_VERSION = os.getenv("MULE_RUNTIME_VERSION", "4.6.0")
    PLUGIN_VERSION = os.getenv("MULE_PLUGIN_VERSION", "4.6.0")
    GROUP_ID = os.getenv("DEFAULT_GROUP_ID", "com.company.migration")

    def __init__(self) -> None:
        self._kb = KnowledgeLoader()

    def generate(self, project: MigrationProject) -> str:
        group_id = os.getenv("DEFAULT_GROUP_ID", self.GROUP_ID)
        mule_version = os.getenv("MULE_RUNTIME_VERSION", self.MULE_VERSION)
        plugin_version = os.getenv("MULE_PLUGIN_VERSION", self.PLUGIN_VERSION)

        deps = self._resolve_dependencies(project)
        shared_libs = self._shared_libraries(project)

        lines = [
            '<?xml version="1.0" encoding="UTF-8"?>',
            '<project xmlns="http://maven.apache.org/POM/4.0.0"',
            '         xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"',
            '         xsi:schemaLocation="http://maven.apache.org/POM/4.0.0 http://maven.apache.org/xsd/maven-4.0.0.xsd">',
            "  <modelVersion>4.0.0</modelVersion>",
            f"  <groupId>{group_id}</groupId>",
            f"  <artifactId>{project.name}</artifactId>",
            "  <version>1.0.0-SNAPSHOT</version>",
            "  <packaging>mule-application</packaging>",
            f"  <name>{project.name}</name>",
            "  <description>Migrated from IBM IIB/ACE by iib-mule-migrator</description>",
            "",
            "  <properties>",
            "    <project.build.sourceEncoding>UTF-8</project.build.sourceEncoding>",
            f"    <mule.maven.plugin.version>{plugin_version}</mule.maven.plugin.version>",
            "    <app.runtime>4.6.0</app.runtime>",
            "  </properties>",
            "",
            "  <repositories>",
            "    <repository>",
            "      <id>anypoint-exchange-v3</id>",
            "      <name>Anypoint Exchange V3</name>",
            "      <url>https://maven.anypoint.mulesoft.com/api/v3/maven</url>",
            "      <layout>default</layout>",
            "    </repository>",
            "    <repository>",
            "      <id>mulesoft-releases</id>",
            "      <name>MuleSoft Releases Repository</name>",
            "      <url>https://repository.mulesoft.org/releases/</url>",
            "      <layout>default</layout>",
            "    </repository>",
            "  </repositories>",
            "",
            "  <pluginRepositories>",
            "    <pluginRepository>",
            "      <id>mulesoft-plugin-releases</id>",
            "      <name>MuleSoft Releases Plugin Repository</name>",
            "      <url>https://repository.mulesoft.org/releases/</url>",
            "      <layout>default</layout>",
            "    </pluginRepository>",
            "  </pluginRepositories>",
            "",
            "  <dependencies>",
        ]
        for dep in deps:
            lines.extend(self._dep_xml(dep))
        lines += [
            "  </dependencies>",
            "",
            "  <build>",
            "    <plugins>",
            "      <plugin>",
            "        <groupId>org.mule.tools.maven</groupId>",
            "        <artifactId>mule-maven-plugin</artifactId>",
            f"        <version>{plugin_version}</version>",
            "        <extensions>true</extensions>",
            "        <configuration>",
            f"          <classifier>mule-application</classifier>",
            "          <appRuntimeVersion>${app.runtime}</appRuntimeVersion>",
        ]
        if shared_libs:
            lines.append("          <sharedLibraries>")
            for lib in shared_libs:
                lines.extend([
                    "            <sharedLibrary>",
                    f"              <groupId>{lib['groupId']}</groupId>",
                    f"              <artifactId>{lib['artifactId']}</artifactId>",
                    "            </sharedLibrary>",
                ])
            lines.append("          </sharedLibraries>")
        lines += [
            "        </configuration>",
            "      </plugin>",
            "    </plugins>",
            "  </build>",
            "</project>",
        ]
        return "\n".join(lines) + "\n"

    def _resolve_dependencies(self, project: MigrationProject) -> list[dict]:
        connector_types = {c.connector_type.split(":")[0] for c in project.connectors}
        deps: dict[str, dict] = {}

        # Always include HTTP
        http = self._kb.get_connector_pom("http")
        if http:
            deps[http["artifactId"]] = http

        for connector_type in connector_types:
            pom = self._kb.get_connector_pom(connector_type)
            if pom:
                deps[pom["artifactId"]] = pom
            else:
                fallback = self._fallback_pom(connector_type)
                if fallback:
                    deps[fallback["artifactId"]] = fallback

        # DB drivers
        for connector in project.connectors:
            if connector.connector_type.startswith("db:"):
                db_type = self._detect_db_type(connector)
                driver = self._kb.get_db_driver(db_type)
                if driver:
                    deps[driver["artifact_id"]] = {
                        "groupId": driver["group_id"],
                        "artifactId": driver["artifact_id"],
                        "version": driver["version"],
                        "classifier": None,
                    }

        # Java assets need java module
        if project.java_assets:
            java_pom = self._kb.get_connector_pom("java_module")
            if java_pom:
                deps[java_pom["artifactId"]] = java_pom

        return list(deps.values())

    def _fallback_pom(self, connector_type: str) -> dict | None:
        mapping = {
            "ibm-mq": {"groupId": "com.mulesoft.connectors", "artifactId": "mule-ibm-mq-connector", "version": "1.6.24", "classifier": "mule-plugin"},
            "jms": {"groupId": "org.mule.connectors", "artifactId": "mule-jms-connector", "version": "1.9.6", "classifier": "mule-plugin"},
            "db": {"groupId": "org.mule.connectors", "artifactId": "mule-db-connector", "version": "1.14.13", "classifier": "mule-plugin"},
            "file": {"groupId": "org.mule.connectors", "artifactId": "mule-file-connector", "version": "1.6.1", "classifier": "mule-plugin"},
            "sftp": {"groupId": "org.mule.connectors", "artifactId": "mule-sftp-connector", "version": "2.4.1", "classifier": "mule-plugin"},
            "wsc": {"groupId": "org.mule.connectors", "artifactId": "mule-wsc-connector", "version": "2.1.1", "classifier": "mule-plugin"},
            "apikit-soap": {"groupId": "org.mule.modules", "artifactId": "mule-soapkit-module", "version": "1.6.0", "classifier": "mule-plugin"},
            "sockets": {"groupId": "org.mule.connectors", "artifactId": "mule-sockets-connector", "version": "1.2.4", "classifier": "mule-plugin"},
            "vm": {"groupId": "org.mule.connectors", "artifactId": "mule-vm-connector", "version": "2.1.1", "classifier": "mule-plugin"},
            "objectstore": {"groupId": "org.mule.connectors", "artifactId": "mule-objectstore-connector", "version": "1.2.5", "classifier": "mule-plugin"},
            "validation": {"groupId": "org.mule.modules", "artifactId": "mule-validation-module", "version": "2.0.6", "classifier": "mule-plugin"},
            "java": {"groupId": "org.mule.modules", "artifactId": "mule-java-module", "version": "1.2.13", "classifier": "mule-plugin"},
            "kafka": {"groupId": "com.mulesoft.connectors", "artifactId": "mule-kafka-connector", "version": "4.5.0", "classifier": "mule-plugin"},
        }
        return mapping.get(connector_type)

    def _shared_libraries(self, project: MigrationProject) -> list[dict]:
        libs: list[dict] = []
        for connector in project.connectors:
            if connector.connector_type.startswith("db:"):
                db_type = self._detect_db_type(connector)
                driver = self._kb.get_db_driver(db_type)
                if driver:
                    libs.append({"groupId": driver["group_id"], "artifactId": driver["artifact_id"]})
        return libs

    @staticmethod
    def _detect_db_type(connector: Connector) -> str:
        cfg = connector.configuration or {}
        url = str(cfg.get("url", "") or cfg.get("dataSourceName", "")).lower()
        if "oracle" in url:
            return "oracle"
        if "sqlserver" in url or "mssql" in url:
            return "mssql"
        if "db2" in url:
            return "db2"
        if "mysql" in url:
            return "mysql"
        if "postgresql" in url or "postgres" in url:
            return "postgresql"
        return "postgresql"  # default

    @staticmethod
    def _dep_xml(dep: dict) -> list[str]:
        lines = [
            "    <dependency>",
            f"      <groupId>{dep['groupId']}</groupId>",
            f"      <artifactId>{dep['artifactId']}</artifactId>",
            f"      <version>{dep['version']}</version>",
        ]
        if dep.get("classifier"):
            lines.append(f"      <classifier>{dep['classifier']}</classifier>")
        lines.append("    </dependency>")
        return lines
