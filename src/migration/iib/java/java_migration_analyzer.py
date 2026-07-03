"""Java source analysis using the IBM API knowledge registry."""
from __future__ import annotations

import re
from pathlib import Path

from migration.iib.ir.iib_ir_models import JavaAsset
from migration.iib.java.java_migration_models import (
    DependencyRecommendation,
    HelperClassPlan,
    JavaApiUsage,
    JavaImportAnalysis,
    JavaImportInfo,
    JavaMigrationAnalysis,
    JavaMigrationDecision,
)
from migration.iib.knowledge.java_api_registry import JavaApiRegistry
from migration.iib.knowledge.models.java_knowledge import JavaKnowledgeEntry, JavaMigrationStrategy
from migration.iib.parsers.java_parser import JavaParser

REFLECTION_PATTERN = re.compile(r"\bClass\.forName\b|\bgetDeclaredMethod\b|\bsetAccessible\b")
NATIVE_PATTERN = re.compile(r"\bnative\s+")
HTTP_PATTERN = re.compile(r"\bHttpURLConnection\b|\bHttpClient\b|org\.apache\.http")
MQ_PATTERN = re.compile(r"\bMQQueue\b|\bMQPut\b|\bMQGet\b|com\.ibm\.mq")
FILE_PATTERN = re.compile(r"\bFileInputStream\b|\bFileOutputStream\b|\bjava\.nio\.file")
JSON_PATTERN = re.compile(r"\bObjectMapper\b|\bGson\b|\bJsonObject\b")
XML_PATTERN = re.compile(r"\bDocumentBuilder\b|\bSAXParser\b|\bTransformer\b")
XPATH_PATTERN = re.compile(r"\bXPath\b|\bXPathFactory\b")
DATABASE_PATTERN = re.compile(r"\bConnection\b|\bPreparedStatement\b|\bStatement\b|java\.sql")
STATIC_METHOD_PATTERN = re.compile(r"\bstatic\s+[\w<>\[\], ?]+\s+(\w+)\s*\(")


class JavaMigrationAnalyzer:
    """Analyze Java source and produce structured migration intelligence."""

    def __init__(self, registry: JavaApiRegistry | None = None) -> None:
        self._registry = registry or JavaApiRegistry()
        self._parser = JavaParser()

    def analyze_asset(self, asset: JavaAsset, *, java_class: str = "") -> JavaMigrationAnalysis:
        source = ""
        if asset.source_file and Path(asset.source_file).exists():
            source = Path(asset.source_file).read_text(encoding="utf-8", errors="ignore")
        parsed = self._parser.parse(Path(asset.source_file)) if asset.source_file else {}
        fqcn = java_class or self._fqcn(asset)
        class_name = fqcn.rsplit(".", 1)[-1] if fqcn else (asset.classes[0] if asset.classes else "Unknown")

        analysis = JavaMigrationAnalysis(
            source_file=asset.source_file,
            class_name=class_name,
            package=asset.package,
            java_class_fqcn=fqcn,
            methods=list(asset.methods or parsed.get("methods", [])),
        )
        analysis.import_analysis = self._analyze_imports(list(asset.imports or parsed.get("imports", [])))
        analysis.api_usages = self._detect_api_usages(source, analysis.import_analysis)
        analysis.features = self._detect_features(source)
        analysis.decisions = self._classify(analysis)
        analysis.helper_plans = self._plan_helpers(analysis, source)
        analysis.dependencies = self._plan_dependencies(analysis)
        analysis.validation_issues = self._validate(source, analysis)
        analysis.overall_strategy = self._overall_strategy(analysis.decisions)
        analysis.confidence = self._confidence(analysis)
        analysis.requires_manual_review = (
            analysis.confidence < 0.8
            or bool(analysis.validation_issues)
            or any(decision.requires_manual_review for decision in analysis.decisions)
            or not analysis.helper_plans
        )
        return analysis

    def analyze_class_name(self, java_class: str) -> JavaMigrationAnalysis:
        """Limited analysis when only the configured javaClass is known."""
        asset = JavaAsset(source_file="", classes=[java_class.rsplit(".", 1)[-1]])
        asset.package = ".".join(java_class.split(".")[:-1]) or None
        return self.analyze_asset(asset, java_class=java_class)

    def analyze_source_file(self, path: Path, *, java_class: str = "") -> JavaMigrationAnalysis:
        parsed = self._parser.parse(path)
        asset = JavaAsset(**parsed)
        return self.analyze_asset(asset, java_class=java_class)

    def _fqcn(self, asset: JavaAsset) -> str:
        if asset.package and asset.classes:
            return f"{asset.package}.{asset.classes[0]}"
        return asset.classes[0] if asset.classes else ""

    def _analyze_imports(self, imports: list[str]) -> JavaImportAnalysis:
        analysis = JavaImportAnalysis()
        for import_path in imports:
            entry = self._registry.resolve_import(import_path)
            if import_path.startswith("com.ibm."):
                category = "ibm"
                analysis.ibm_packages.append(import_path)
            elif entry and entry.categories:
                category = entry.categories[0]
                if category in {"database", "http", "mq", "xml", "json"}:
                    analysis.third_party_packages.append(import_path)
                else:
                    analysis.third_party_packages.append(import_path)
            elif import_path.startswith("java.") or import_path.startswith("javax."):
                category = "standard"
                analysis.standard_packages.append(import_path)
            else:
                category = "third_party"
                analysis.third_party_packages.append(import_path)
                if entry is None:
                    analysis.unsupported_imports.append(import_path)

            strategy = entry.migration_strategy.value if entry else JavaMigrationStrategy.MANUAL_MIGRATION.value
            analysis.imports.append(
                JavaImportInfo(
                    import_path=import_path,
                    category=category,
                    migration_strategy=strategy,
                    knowledge_ref=entry.lookup_key if entry else "",
                    unsupported=entry is None and category == "third_party",
                )
            )
        return analysis

    def _detect_api_usages(self, source: str, import_analysis: JavaImportAnalysis) -> list[JavaApiUsage]:
        usages: list[JavaApiUsage] = []
        seen: set[str] = set()

        for entry in self._registry.detect_in_source(source):
            if entry.api_name in seen:
                continue
            seen.add(entry.api_name)
            usages.append(self._usage_from_entry(entry, source))

        for import_info in import_analysis.imports:
            if import_info.knowledge_ref and import_info.knowledge_ref not in seen:
                entry = self._registry.get_api(import_info.knowledge_ref) or self._registry.resolve_import(
                    import_info.import_path
                )
                if entry and entry.api_name:
                    seen.add(entry.api_name)
                    usages.append(self._usage_from_entry(entry, source, import_path=import_info.import_path))
        return usages

    def _usage_from_entry(
        self,
        entry: JavaKnowledgeEntry,
        source: str,
        *,
        import_path: str = "",
    ) -> JavaApiUsage:
        usage_kind = "import"
        if entry.api_name and re.search(rf"\b{re.escape(entry.api_name)}\s*\.", source):
            usage_kind = "instance"
        elif entry.api_name and re.search(rf"\b{re.escape(entry.api_name)}\s*\(", source):
            usage_kind = "constructor"
        elif STATIC_METHOD_PATTERN.search(source) and "static" in source:
            usage_kind = "static"
        return JavaApiUsage(
            api_name=entry.api_name or entry.lookup_key,
            package=entry.package,
            import_path=import_path,
            usage_kind=usage_kind,
            migration_strategy=entry.migration_strategy.value,
            mule_equivalent=entry.mule_equivalent,
            replacement_class=entry.replacement_class,
            confidence=entry.confidence,
            reason=entry.purpose,
            evidence=f"knowledge:{entry.lookup_key}",
            knowledge_ref=entry.lookup_key,
            automatic_migration_supported=entry.automatic_migration_supported,
        )

    def _detect_features(self, source: str) -> list[str]:
        features: list[str] = []
        checks = [
            (REFLECTION_PATTERN, "reflection"),
            (NATIVE_PATTERN, "native_code"),
            (DATABASE_PATTERN, "database"),
            (HTTP_PATTERN, "http"),
            (MQ_PATTERN, "mq"),
            (FILE_PATTERN, "file_io"),
            (JSON_PATTERN, "json"),
            (XML_PATTERN, "xml"),
            (XPATH_PATTERN, "xpath"),
        ]
        for pattern, name in checks:
            if pattern.search(source):
                features.append(name)
        if "static" in source:
            features.append("static_methods")
        if re.search(r"\bcatch\s*\(", source):
            features.append("exception_handling")
        if "evaluate(" in source:
            features.append("javacompute_entrypoint")
        return sorted(set(features))

    def _classify(self, analysis: JavaMigrationAnalysis) -> list[JavaMigrationDecision]:
        decisions: list[JavaMigrationDecision] = []
        for usage in analysis.api_usages:
            decisions.append(
                JavaMigrationDecision(
                    scope="api",
                    name=usage.api_name,
                    strategy=usage.migration_strategy,
                    confidence=usage.confidence,
                    reason=usage.reason,
                    evidence=usage.evidence,
                    mule_equivalent=usage.mule_equivalent,
                    requires_manual_review=not usage.automatic_migration_supported,
                )
            )
        for feature in analysis.features:
            strategy = JavaMigrationStrategy.MANUAL_MIGRATION.value
            if feature == "database":
                strategy = JavaMigrationStrategy.REPLACE_MULE_CONNECTOR.value
            elif feature in {"json", "xml", "xpath"}:
                strategy = JavaMigrationStrategy.CONVERT_TO_DATAWEAVE.value
            elif feature == "http":
                strategy = JavaMigrationStrategy.REPLACE_MULE_CONNECTOR.value
            elif feature == "mq":
                strategy = JavaMigrationStrategy.REPLACE_MULE_CONNECTOR.value
            elif feature == "static_methods":
                strategy = JavaMigrationStrategy.KEEP_JAVA_HELPER.value
            decisions.append(
                JavaMigrationDecision(
                    scope="feature",
                    name=feature,
                    strategy=strategy,
                    confidence=0.7 if feature in {"reflection", "native_code"} else 0.8,
                    reason=f"Detected {feature} usage in Java source",
                    evidence=f"feature:{feature}",
                    requires_manual_review=feature in {"reflection", "native_code"},
                )
            )
        if not decisions:
            decisions.append(
                JavaMigrationDecision(
                    scope="class",
                    name=analysis.class_name,
                    strategy=JavaMigrationStrategy.KEEP_JAVA_HELPER.value,
                    confidence=0.85,
                    reason="No IBM-specific APIs detected — safe to keep as Java helper",
                    evidence="no_ibm_api",
                    requires_manual_review=False,
                )
            )
        return decisions

    def _plan_helpers(self, analysis: JavaMigrationAnalysis, source: str) -> list[HelperClassPlan]:
        plans: list[HelperClassPlan] = []
        wrapper_needed = any(
            usage.migration_strategy in {JavaMigrationStrategy.GENERATE_WRAPPER.value, JavaMigrationStrategy.JAVA_MODULE.value}
            for usage in analysis.api_usages
        ) or "javacompute_entrypoint" in analysis.features

        if not wrapper_needed and analysis.api_usages:
            wrapper_needed = any(not usage.automatic_migration_supported for usage in analysis.api_usages)

        if wrapper_needed or "evaluate(" in source or analysis.api_usages:
            helper_name = f"{analysis.class_name}MuleAdapter"
            package = analysis.package or "com.migration.helpers"
            evaluate_method = "evaluate" if "evaluate" in analysis.methods else (analysis.methods[0] if analysis.methods else "execute")
            plans.append(
                HelperClassPlan(
                    class_name=helper_name,
                    package=package,
                    source_class=analysis.java_class_fqcn or analysis.class_name,
                    required_imports=[
                        "org.mule.runtime.api.event.Event",
                        "org.mule.runtime.api.message.Message",
                    ],
                    methods=[evaluate_method],
                    dependencies=["mule-java-module"],
                    wrapper_methods=[
                        {
                            "name": evaluate_method,
                            "delegates_to": analysis.java_class_fqcn or analysis.class_name,
                            "signature": "public static Object evaluate(Event event)",
                            "maps": "MbMessageAssembly -> Event",
                        }
                    ],
                    mule_invocation={
                        "processor_type": "java:invoke-static",
                        "class": f"{package}.{helper_name}",
                        "method": f"{evaluate_method}(org.mule.runtime.api.event.Event)",
                    },
                    manual_review_required=bool(analysis.api_usages),
                    reason="IBM JavaCompute entrypoint requires Mule Event wrapper",
                    confidence=0.75 if analysis.api_usages else 0.9,
                )
            )
        return plans

    def _plan_dependencies(self, analysis: JavaMigrationAnalysis) -> list[DependencyRecommendation]:
        deps: list[DependencyRecommendation] = []
        seen: set[str] = set()
        for usage in analysis.api_usages:
            entry = self._registry.get_api(usage.api_name)
            if not entry:
                continue
            for dep in entry.dependency_requirements:
                if dep in seen:
                    continue
                seen.add(dep)
                pom = self._registry.loader.get_connector_pom(dep) or {}
                deps.append(
                    DependencyRecommendation(
                        dependency_key=dep,
                        group_id=pom.get("groupId", ""),
                        artifact_id=pom.get("artifactId", dep),
                        reason=f"Required for {usage.api_name} migration",
                        required=True,
                    )
                )
        if analysis.features:
            feature_deps = {
                "database": "database",
                "http": "http",
                "mq": "ibm_mq",
            }
            for feature, dep_key in feature_deps.items():
                if feature in analysis.features and dep_key not in seen:
                    seen.add(dep_key)
                    pom = self._registry.loader.get_connector_pom(dep_key) or {}
                    deps.append(
                        DependencyRecommendation(
                            dependency_key=dep_key,
                            group_id=pom.get("groupId", ""),
                            artifact_id=pom.get("artifactId", dep_key),
                            reason=f"Detected {feature} usage",
                            required=False,
                        )
                    )
        if not deps:
            deps.append(
                DependencyRecommendation(
                    dependency_key="java_module",
                    group_id="org.mule.modules",
                    artifact_id="mule-java-module",
                    reason="JavaCompute migration requires Mule Java module",
                    required=True,
                )
            )
        return deps

    def _validate(self, source: str, analysis: JavaMigrationAnalysis) -> list[str]:
        issues: list[str] = []
        if REFLECTION_PATTERN.search(source):
            issues.append("reflection_usage:warning")
        if NATIVE_PATTERN.search(source):
            issues.append("native_code:error")
        for import_path in analysis.import_analysis.unsupported_imports:
            issues.append(f"unsupported_library:{import_path}:warning")
        if analysis.api_usages and not analysis.helper_plans:
            issues.append("missing_helper_plan:error")
        for usage in analysis.api_usages:
            entry = self._registry.get_api(usage.api_name)
            if entry:
                for rule_id in entry.validation_rules:
                    rule = self._registry.get_validation_rule(rule_id)
                    if rule:
                        issues.append(f"{rule_id}:{rule.get('severity', 'warning')}")
        return sorted(set(issues))

    def _overall_strategy(self, decisions: list[JavaMigrationDecision]) -> str:
        if not decisions:
            return JavaMigrationStrategy.KEEP_JAVA_HELPER.value
        strategies = {decision.strategy for decision in decisions}
        if JavaMigrationStrategy.KEEP_JAVA_HELPER.value in strategies and len(strategies) == 1:
            return JavaMigrationStrategy.KEEP_JAVA_HELPER.value
        priority = [
            JavaMigrationStrategy.MANUAL_MIGRATION.value,
            JavaMigrationStrategy.GENERATE_WRAPPER.value,
            JavaMigrationStrategy.JAVA_MODULE.value,
            JavaMigrationStrategy.REPLACE_MULE_CONNECTOR.value,
            JavaMigrationStrategy.CONVERT_TO_DATAWEAVE.value,
            JavaMigrationStrategy.REPLACE_MULE_PROCESSOR.value,
            JavaMigrationStrategy.KEEP_JAVA_HELPER.value,
        ]
        for candidate in priority:
            if candidate in strategies:
                return candidate
        return decisions[0].strategy

    def _confidence(self, analysis: JavaMigrationAnalysis) -> float:
        if not analysis.decisions:
            return 0.85
        return min(decision.confidence for decision in analysis.decisions)
