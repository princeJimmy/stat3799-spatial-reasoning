from __future__ import annotations


QWEN_TOOL_CALL_INSTRUCTION = """For each function call, return a JSON object with function name and arguments within <tool_call></tool_call> XML tags:

<tool_call>
{"name": <function-name>, "arguments": <args-json-object>}
</tool_call>"""

