"""HTML migration report generator.

Produces migration-report.html with:
- Source inventory
- Conversion percentage and progress bars
- Node-by-node before/after mapping table
- Manual remediation task list
- Risk area assessment
"""
from __future__ import annotations

import datetime
from pathlib import Path
from typing import Any

from migration.iib.knowledge.loader import KnowledgeLoader


class MigrationReportGenerator:
    def __init__(self) -> None:
        self._kb = KnowledgeLoader()

    def generate(self, analysis: dict[str, Any], migration_id: str = "", project_path: str = "") -> str:
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        automation_pct = analysis.get("automationPercentage", 0)
        manual_pct = 100 - automation_pct
        nodes_by_kind = analysis.get("nodesByKind", {})
        manual_items = analysis.get("manualRemediationItems", [])
        complexity = analysis.get("complexityScore", "UNKNOWN")
        color_map = {"LOW": "#28a745", "MEDIUM": "#ffc107", "HIGH": "#fd7e14", "VERY HIGH": "#dc3545", "UNKNOWN": "#6c757d"}
        complexity_color = color_map.get(complexity, "#6c757d")

        node_rows = self._build_node_rows(nodes_by_kind)
        manual_rows = self._build_manual_rows(manual_items)
        risk_rows = self._build_risk_rows(analysis)
        before_after_rows = self._build_before_after_rows(nodes_by_kind)

        return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8"/>
  <meta name="viewport" content="width=device-width, initial-scale=1.0"/>
  <title>IIB → Mule 4 Migration Report</title>
  <style>
    :root {{
      --primary: #0052cc;
      --success: #28a745;
      --warning: #ffc107;
      --danger: #dc3545;
      --info: #17a2b8;
      --light: #f8f9fa;
      --dark: #343a40;
    }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; background: #f5f5f5; color: #333; }}
    header {{ background: var(--primary); color: white; padding: 24px 40px; }}
    header h1 {{ font-size: 1.8rem; }}
    header p {{ opacity: 0.85; margin-top: 4px; }}
    .container {{ max-width: 1200px; margin: 0 auto; padding: 24px 40px; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 16px; margin: 24px 0; }}
    .card {{ background: white; border-radius: 8px; padding: 20px; box-shadow: 0 1px 4px rgba(0,0,0,.1); }}
    .card h3 {{ font-size: 0.85rem; text-transform: uppercase; letter-spacing: .5px; color: #666; margin-bottom: 8px; }}
    .card .value {{ font-size: 2rem; font-weight: 700; }}
    .card .value.green {{ color: var(--success); }}
    .card .value.orange {{ color: #fd7e14; }}
    .card .value.red {{ color: var(--danger); }}
    .progress-bar-wrap {{ background: #e9ecef; border-radius: 8px; height: 20px; margin: 8px 0; overflow: hidden; }}
    .progress-bar {{ height: 100%; border-radius: 8px; display: flex; align-items: center; justify-content: center; color: white; font-size: 0.8rem; font-weight: 600; transition: width .5s; }}
    .section {{ background: white; border-radius: 8px; padding: 24px; margin: 20px 0; box-shadow: 0 1px 4px rgba(0,0,0,.1); }}
    .section h2 {{ font-size: 1.2rem; font-weight: 700; margin-bottom: 16px; border-bottom: 2px solid var(--primary); padding-bottom: 8px; color: var(--primary); }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.9rem; }}
    th {{ background: var(--primary); color: white; padding: 10px 14px; text-align: left; }}
    td {{ padding: 10px 14px; border-bottom: 1px solid #e9ecef; }}
    tr:nth-child(even) td {{ background: #f8f9fa; }}
    .badge {{ display: inline-block; padding: 3px 10px; border-radius: 20px; font-size: 0.78rem; font-weight: 600; }}
    .badge-success {{ background: #d4edda; color: #155724; }}
    .badge-warning {{ background: #fff3cd; color: #856404; }}
    .badge-danger {{ background: #f8d7da; color: #721c24; }}
    .badge-info {{ background: #d1ecf1; color: #0c5460; }}
    .complexity-badge {{ padding: 4px 14px; border-radius: 20px; color: white; font-weight: 600; background: {complexity_color}; }}
    .risk-icon {{ font-size: 1.2rem; }}
    footer {{ text-align: center; padding: 20px; color: #999; font-size: 0.85rem; }}
  </style>
</head>
<body>
<header>
  <h1>IIB/ACE → Mule 4 Migration Report</h1>
  <p>Generated: {now} | Migration ID: {migration_id or 'N/A'} | Source: {project_path or analysis.get('sourceProject', 'N/A')}</p>
</header>
<div class="container">

  <!-- Summary Cards -->
  <div class="grid">
    <div class="card">
      <h3>Applications</h3>
      <div class="value">{analysis.get('applications', 0)}</div>
    </div>
    <div class="card">
      <h3>Flows</h3>
      <div class="value">{analysis.get('flows', 0)}</div>
    </div>
    <div class="card">
      <h3>Subflows</h3>
      <div class="value">{analysis.get('subflows', 0)}</div>
    </div>
    <div class="card">
      <h3>ESQL Modules</h3>
      <div class="value">{analysis.get('esqlModules', 0)}</div>
    </div>
    <div class="card">
      <h3>Schemas (XSD)</h3>
      <div class="value">{analysis.get('schemas', 0)}</div>
    </div>
    <div class="card">
      <h3>Services (WSDL)</h3>
      <div class="value">{analysis.get('services', 0)}</div>
    </div>
    <div class="card">
      <h3>Java Assets</h3>
      <div class="value {'orange' if analysis.get('javaAssets', 0) > 0 else 'green'}">{analysis.get('javaAssets', 0)}</div>
    </div>
    <div class="card">
      <h3>Complexity</h3>
      <div style="margin-top:8px;"><span class="complexity-badge">{complexity}</span></div>
    </div>
  </div>

  <!-- Automation Coverage -->
  <div class="section">
    <h2>Automation Coverage</h2>
    <div style="display:flex;gap:40px;align-items:center;">
      <div style="flex:1;">
        <p style="margin-bottom:6px;font-weight:600;">Automated Conversion: {automation_pct}%</p>
        <div class="progress-bar-wrap">
          <div class="progress-bar" style="width:{automation_pct}%;background:{'#28a745' if automation_pct >= 80 else '#ffc107' if automation_pct >= 60 else '#dc3545'};">
            {automation_pct}%
          </div>
        </div>
        <p style="margin-top:6px;font-weight:600;">Manual Effort Required: {manual_pct}%</p>
        <div class="progress-bar-wrap">
          <div class="progress-bar" style="width:{manual_pct}%;background:{'#dc3545' if manual_pct > 30 else '#ffc107' if manual_pct > 10 else '#28a745'};">
            {manual_pct}%
          </div>
        </div>
      </div>
      <div style="text-align:center;padding:20px;">
        <div style="font-size:3rem;font-weight:800;color:{'#28a745' if automation_pct >= 80 else '#ffc107' if automation_pct >= 60 else '#dc3545'};">{automation_pct}%</div>
        <div style="font-size:1rem;color:#666;">Overall Automation</div>
      </div>
    </div>
  </div>

  <!-- Node Distribution -->
  <div class="section">
    <h2>Source Inventory – Node Distribution</h2>
    <table>
      <thead><tr><th>IIB/ACE Node Type</th><th>Count</th><th>Mule Equivalent</th><th>Automation Level</th></tr></thead>
      <tbody>{node_rows}</tbody>
    </table>
  </div>

  <!-- Before/After Mapping -->
  <div class="section">
    <h2>Before / After Migration Mapping</h2>
    <table>
      <thead><tr><th>IIB Source Component</th><th>Category</th><th>Mule 4 Target</th><th>Notes</th></tr></thead>
      <tbody>{before_after_rows}</tbody>
    </table>
  </div>

  <!-- Manual Remediation Items -->
  <div class="section">
    <h2>Manual Remediation Tasks ({len(manual_items)} items)</h2>
    {'<p style="color:#28a745;font-weight:600;">✓ No manual remediation required – full automation achieved!</p>' if not manual_items else f'''
    <table>
      <thead><tr><th>#</th><th>Description</th><th>Priority</th></tr></thead>
      <tbody>{manual_rows}</tbody>
    </table>'''}
  </div>

  <!-- Risk Assessment -->
  <div class="section">
    <h2>Risk Assessment</h2>
    <table>
      <thead><tr><th>Risk Area</th><th>Level</th><th>Description</th><th>Recommendation</th></tr></thead>
      <tbody>{risk_rows}</tbody>
    </table>
  </div>

  <!-- Files Converted -->
  <div class="section">
    <h2>Conversion Statistics</h2>
    <table>
      <thead><tr><th>Category</th><th>Count</th></tr></thead>
      <tbody>
        <tr><td>Message Flows</td><td>{analysis.get('flows', 0)}</td></tr>
        <tr><td>Subflows</td><td>{analysis.get('subflows', 0)}</td></tr>
        <tr><td>ESQL → DataWeave Transformations</td><td>{analysis.get('esqlModules', 0)}</td></tr>
        <tr><td>XSD Schemas Migrated</td><td>{analysis.get('schemas', 0)}</td></tr>
        <tr><td>WSDL Services Migrated</td><td>{analysis.get('services', 0)}</td></tr>
        <tr><td>Connectors Generated</td><td>{analysis.get('connectors', 0)}</td></tr>
        <tr><td>Java Assets (require review)</td><td>{analysis.get('javaAssets', 0)}</td></tr>
        <tr><td>Total Source Files</td><td>{analysis.get('sourceFiles', 0)}</td></tr>
      </tbody>
    </table>
  </div>

</div>
<footer>
  <p>Generated by <strong>iib-mule-migrator v1.0.0</strong> | IBM IIB/ACE → MuleSoft Mule 4 Migration Accelerator</p>
</footer>
</body>
</html>"""

    def _build_node_rows(self, nodes_by_kind: dict[str, int]) -> str:
        if not nodes_by_kind:
            return '<tr><td colspan="4">No nodes analyzed.</td></tr>'
        rows = []
        for kind, count in sorted(nodes_by_kind.items(), key=lambda x: -x[1]):
            mule_eq = self._kb.get_mule_equivalent(kind)
            level = self._kb.get_automation_level(kind)
            badge_cls = {"FULL": "badge-success", "PARTIAL": "badge-warning", "NONE": "badge-danger"}.get(level, "badge-info")
            rows.append(f"<tr><td>{kind}</td><td>{count}</td><td><code>{mule_eq}</code></td>"
                        f'<td><span class="badge {badge_cls}">{level}</span></td></tr>')
        return "\n".join(rows)

    def _build_manual_rows(self, items: list[str]) -> str:
        rows = []
        for i, item in enumerate(items, 1):
            priority = "HIGH" if "JavaCompute" in item or "IBM broker" in item else "MEDIUM"
            p_badge = "badge-danger" if priority == "HIGH" else "badge-warning"
            rows.append(f'<tr><td>{i}</td><td>{item}</td><td><span class="badge {p_badge}">{priority}</span></td></tr>')
        return "\n".join(rows)

    def _build_risk_rows(self, analysis: dict) -> str:
        risks = []
        java_count = analysis.get("javaAssets", 0)
        if java_count > 0:
            risks.append(("JavaCompute Migration", "HIGH", f"{java_count} Java asset(s) use IBM broker API", "Refactor to use MuleEventContext or native DataWeave"))
        nodes_by_kind = analysis.get("nodesByKind", {})
        if nodes_by_kind.get("Database", 0) > 0:
            risks.append(("Database Queries", "MEDIUM", "ESQL DB queries require SQL review", "Validate SQL compatibility with target DB"))
        if nodes_by_kind.get("XSLTransform", 0) > 0:
            risks.append(("XSLT Transforms", "MEDIUM", "XSLT files may need DataWeave conversion", "Test XML output equivalence"))
        if nodes_by_kind.get("SecurityPEP", 0) > 0:
            risks.append(("Security Policies", "HIGH", "SecurityPEP requires API Gateway policy configuration", "Configure OAuth2 / JWT policy in Anypoint Manager"))
        if analysis.get("services", 0) > 0:
            risks.append(("WSDL/SOAP Services", "MEDIUM", "SOAP services require WSDL review", "Validate generated RAML and WSDL endpoints"))
        if not risks:
            risks.append(("No High Risks", "LOW", "Migration appears straightforward", "Perform standard unit testing"))
        rows = []
        for area, level, desc, rec in risks:
            level_badge = {"HIGH": "badge-danger", "MEDIUM": "badge-warning", "LOW": "badge-success"}.get(level, "badge-info")
            rows.append(f'<tr><td>{area}</td><td><span class="badge {level_badge}">{level}</span></td><td>{desc}</td><td>{rec}</td></tr>')
        return "\n".join(rows)

    def _build_before_after_rows(self, nodes_by_kind: dict[str, int]) -> str:
        if not nodes_by_kind:
            return '<tr><td colspan="4">No mappings available.</td></tr>'
        rows = []
        seen = set()
        for kind in nodes_by_kind:
            if kind in seen:
                continue
            seen.add(kind)
            node_info = self._kb.get_node(kind)
            if not node_info:
                rows.append(f"<tr><td>{kind}</td><td>unknown</td><td><em>No mapping</em></td><td>Manual review</td></tr>")
                continue
            mule_eq = node_info.get("mule_equivalent", "logger")
            category = node_info.get("category", "")
            auto = node_info.get("automation_level", "NONE")
            note = "Auto-generated" if auto == "FULL" else ("Partially generated" if auto == "PARTIAL" else "Manual migration required")
            rows.append(f"<tr><td><code>{kind}</code></td><td>{category}</td><td><code>{mule_eq}</code></td><td>{note}</td></tr>")
        return "\n".join(rows)
