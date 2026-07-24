"""Window-budget — summarization subsystem barrel (port of TS
``src/window-budget/summarize/index.ts``).

Model-driven condensing of the dropped transcript prefix into one synthetic
summary message, with re-authored prompts (new section names + a new tag
vocabulary). Branch-archival folds in behind the scope flag —
:func:`condense_scope` is the branch entrypoint over the same
:func:`summarize` core.
"""

from ..contract import (
    AgentMessage,
    CompleteFn,
    CondenseScope,
    Model,
    Summary,
)
from .condense import SummarizeDeps, condense_scope, summarize
from .prompt import CONDENSER_BRIEF, build_summary_prompt, flatten_transcript

__all__ = [
    "AgentMessage",
    "CONDENSER_BRIEF",
    "CompleteFn",
    "CondenseScope",
    "Model",
    "SummarizeDeps",
    "Summary",
    "build_summary_prompt",
    "condense_scope",
    "flatten_transcript",
    "summarize",
]
