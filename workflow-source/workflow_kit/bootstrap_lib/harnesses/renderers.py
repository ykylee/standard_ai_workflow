"""Per-harness renderers and write_*_harness_files dispatchers.

Facade module re-exporting per-harness renderer submodules for backwards
compatibility. New code may import directly from the harness submodule.
"""

from __future__ import annotations

from workflow_kit.bootstrap_lib.harnesses.agents_md import (
    PI_DEV_SUPPLEMENT_HEADING,
    antigravity_agents_path,
    pi_dev_agents_supplement,
    render_antigravity_agents,
    render_codex_agents,
    render_codex_config_example,
    render_pi_dev_agents,
    write_antigravity_harness_files,
    write_codex_harness_files,
    write_pi_dev_harness_files,
)
from workflow_kit.bootstrap_lib.harnesses.claude_code import (
    _ENTRY_COMMAND_BLURBS,
    render_claude_code_agents,
    render_claude_code_backlog_update_command,
    render_claude_code_compact_relay_command,
    render_claude_code_doc_sync_command,
    render_claude_code_plan_import_command,
    render_claude_code_session_end_command,
    render_claude_code_session_start_command,
    render_claude_code_skill,
    render_claude_code_workbench_command,
    render_entry_command_list,
    write_claude_code_harness_files,
)
from workflow_kit.bootstrap_lib.harnesses.grok_build import (
    render_grok_build_agents,
    render_grok_build_config_example,
    render_grok_build_skill,
    write_grok_build_harness_files,
)
from workflow_kit.bootstrap_lib.harnesses.minimax import (
    minimax_agents_path,
    render_minimax_agents,
    render_minimax_code_worker,
    render_minimax_config_example,
    render_minimax_doc_worker,
    render_minimax_orchestrator,
    render_minimax_validation_worker,
    render_minimax_worker,
    write_minimax_code_harness_files,
)
from workflow_kit.bootstrap_lib.harnesses.opencode import (
    render_opencode_agent,
    render_opencode_code_worker_agent,
    render_opencode_config,
    render_opencode_doc_worker_agent,
    render_opencode_skill,
    render_opencode_validation_worker_agent,
    render_opencode_worker_agent,
    write_opencode_harness_files,
)
from workflow_kit.bootstrap_lib.harnesses.other_harnesses import (
    render_aider_config_example,
    render_aider_conventions,
    render_codewhale_skill,
    render_custom_skill_template,
    render_goose_config,
    write_aider_harness_files,
    write_codewhale_harness_files,
    write_custom_harness_files,
    write_goose_harness_files,
    write_mavis_harness_files,
)

__all__ = [
    "PI_DEV_SUPPLEMENT_HEADING",
    "_ENTRY_COMMAND_BLURBS",
    "antigravity_agents_path",
    "minimax_agents_path",
    "pi_dev_agents_supplement",
    "render_aider_config_example",
    "render_aider_conventions",
    "render_antigravity_agents",
    "render_claude_code_agents",
    "render_claude_code_backlog_update_command",
    "render_claude_code_compact_relay_command",
    "render_claude_code_doc_sync_command",
    "render_claude_code_plan_import_command",
    "render_claude_code_session_end_command",
    "render_claude_code_session_start_command",
    "render_claude_code_skill",
    "render_claude_code_workbench_command",
    "render_codewhale_skill",
    "render_codex_agents",
    "render_codex_config_example",
    "render_custom_skill_template",
    "render_entry_command_list",
    "render_goose_config",
    "render_grok_build_agents",
    "render_grok_build_config_example",
    "render_grok_build_skill",
    "render_minimax_agents",
    "render_minimax_code_worker",
    "render_minimax_config_example",
    "render_minimax_doc_worker",
    "render_minimax_orchestrator",
    "render_minimax_validation_worker",
    "render_minimax_worker",
    "render_opencode_agent",
    "render_opencode_code_worker_agent",
    "render_opencode_config",
    "render_opencode_doc_worker_agent",
    "render_opencode_skill",
    "render_opencode_validation_worker_agent",
    "render_opencode_worker_agent",
    "render_pi_dev_agents",
    "write_aider_harness_files",
    "write_antigravity_harness_files",
    "write_claude_code_harness_files",
    "write_codewhale_harness_files",
    "write_codex_harness_files",
    "write_custom_harness_files",
    "write_goose_harness_files",
    "write_grok_build_harness_files",
    "write_mavis_harness_files",
    "write_minimax_code_harness_files",
    "write_opencode_harness_files",
    "write_pi_dev_harness_files",
]


# ---------------------------------------------------------------------------
# Self-check: HARNESS_SPECS (single source of truth for harness metadata) must
# agree with HARNESS_FILE_BUILDERS (the actual renderer registry).
# ---------------------------------------------------------------------------
def _verify_harness_registry_consistency() -> None:
    from workflow_kit.bootstrap_lib.harnesses import (
        HARNESS_FILE_BUILDERS,
        HARNESS_SPECS,
        SUPPORTED_HARNESSES,
    )

    spec_keys = set(HARNESS_SPECS)
    builder_keys = set(HARNESS_FILE_BUILDERS)
    supported = set(SUPPORTED_HARNESSES)
    missing_builder = sorted(spec_keys - builder_keys)
    missing_spec = sorted(builder_keys - spec_keys)
    missing_supported = sorted(supported - spec_keys)
    if missing_builder or missing_spec or missing_supported:
        problems = []
        if missing_builder:
            problems.append(
                "HARNESS_SPECS has entries without a renderer: " + ", ".join(missing_builder)
            )
        if missing_spec:
            problems.append(
                "HARNESS_FILE_BUILDERS has entries without a spec: " + ", ".join(missing_spec)
            )
        if missing_supported:
            problems.append(
                "SUPPORTED_HARNESSES has entries without a spec: "
                + ", ".join(missing_supported)
            )
        raise RuntimeError(
            "Harness registry drift detected. The single source of truth is "
            "HARNESS_SPECS; fix the following before releasing:\n  - "
            + "\n  - ".join(problems)
        )


_verify_harness_registry_consistency()
