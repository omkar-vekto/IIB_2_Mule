"""Centralized Mule XML identifiers used across generated artifacts."""
from __future__ import annotations

import re

from migration.iib.ir.iib_ir_models import MigrationProject


class MuleNames:
    def __init__(self, project: MigrationProject) -> None:
        self.project = project

    @staticmethod
    def safe(value: str) -> str:
        cleaned = re.sub(r"[^a-zA-Z0-9_\-]", "_", str(value)).strip("_")
        if not cleaned:
            return "migration"
        if cleaned[0].isdigit():
            return f"app_{cleaned}"
        return cleaned

    def name(self, suffix: str) -> str:
        return self.safe(suffix)

    @property
    def global_error_handler(self) -> str:
        return self.name("globalErrorHandler")

    @property
    def secure_config(self) -> str:
        return self.name("secureConfig")

    @property
    def tls_context(self) -> str:
        return self.name("tlsContext")

    @property
    def http_listener_config(self) -> str:
        return self.name("httpListenerConfig")

    @property
    def http_request_config(self) -> str:
        return self.name("httpRequestConfig")

    @property
    def ibm_mq_config(self) -> str:
        return self.name("ibmMqConfig")

    @property
    def jms_config(self) -> str:
        return self.name("jmsConfig")

    @property
    def db_config(self) -> str:
        return self.name("dbConfig")

    @property
    def file_config(self) -> str:
        return self.name("fileConfig")

    @property
    def sftp_config(self) -> str:
        return self.name("sftpConfig")

    @property
    def wsc_config(self) -> str:
        return self.name("wscConfig")

    @property
    def soapkit_config(self) -> str:
        return self.name("soapkitConfig")

    @property
    def vm_config(self) -> str:
        return self.name("vmConfig")

    @property
    def os_config(self) -> str:
        return self.name("osConfig")
