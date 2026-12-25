"""Tests for the loop, using a pretend model. No Ollama needed."""
from agent import agent, tools


def tool_call(name, **args):
    return {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": name, "arguments": args}}]}


def final(text):
    return {"role": "assistant", "content": text}


def scripted(*replies):
    """A pretend model that returns the given replies one by one."""
    it = iter(replies)
    seen = []

    def fake(messages):
        seen.append(list(messages))
        return next(it)

    fake.seen = seen
    return fake


def test_answers_directly_without_tools():
    out = agent.run_agent("hi", chat_fn=scripted(final("Hello!")))
    assert out["answer"] == "Hello!" and out["steps"] == 1 and out["tool_calls"] == []


def test_uses_a_tool_then_answers():
    fake = scripted(tool_call("calculator", expression="2 + 2"), final("It is 4."))
    out = agent.run_agent("what is 2+2?", chat_fn=fake)
    assert out["answer"] == "It is 4." and out["steps"] == 2
    assert out["tool_calls"][0]["result"] == {"result": 4}
    last = fake.seen[1][-1]  # the model's second call must have seen the tool result
    assert last["role"] == "tool" and '"result": 4' in last["content"]


def test_bad_tool_call_becomes_an_error_the_model_can_read():
    fake = scripted(tool_call("calculator", expression="1/0"), tool_call("calculator", expression="1/1"), final("1"))
    out = agent.run_agent("x", chat_fn=fake)
    assert "error" in out["tool_calls"][0]["result"]
    assert out["tool_calls"][1]["result"] == {"result": 1.0}


def test_unknown_tool_does_not_crash():
    out = agent.run_agent("x", chat_fn=scripted(tool_call("make_coffee"), final("sorry")))
    assert "error" in out["tool_calls"][0]["result"] and out["answer"] == "sorry"


def test_stops_at_max_steps():
    loop = [tool_call("calculator", expression=f"1+{i}") for i in range(10)]
    out = agent.run_agent("x", chat_fn=scripted(*loop), max_steps=3)
    assert out["stopped"] == "max_steps" and out["steps"] == 3 and len(out["tool_calls"]) == 3


def test_arguments_as_json_string_are_accepted():
    reply = {"role": "assistant", "content": "", "tool_calls": [
        {"function": {"name": "calculator", "arguments": '{"expression": "3*3"}'}}]}
    out = agent.run_agent("x", chat_fn=scripted(reply, final("9")))
    assert out["tool_calls"][0]["result"] == {"result": 9}


def test_broken_json_arguments_give_an_error():
    reply = {"role": "assistant", "content": "", "tool_calls": [
        {"function": {"name": "calculator", "arguments": "{not json"}}]}
    out = agent.run_agent("x", chat_fn=scripted(reply, final("ok")))
    assert "error" in out["tool_calls"][0]["result"]


def test_system_prompt_names_every_tool():
    for name in tools.TOOL_FUNCS:
        assert name in agent.SYSTEM_PROMPT


def test_tool_call_written_as_text_is_still_run():
    # real failure: llama3.1:8b typed the call into its answer instead of making it
    text = 'Let me try again.\n\n{"name": "calculator", "parameters": {"expression": "5*5"}}'
    out = agent.run_agent("x", chat_fn=scripted(final(text), final("25")))
    assert out["tool_calls"][0]["result"] == {"result": 25} and out["answer"] == "25"


def test_normal_answers_with_braces_are_left_alone():
    for text in ['Use {this} please', '{"name": "Bob", "arguments": {}}', '{"a": 1}', '{"name": ["x"]}']:
        out = agent.run_agent("x", chat_fn=scripted(final(text)))
        assert out["answer"] == text and out["tool_calls"] == []


def test_broken_typed_call_is_not_shown_as_the_answer():
    # real failure: the answer was a tool call with a missing quote
    broken = 'Trying again: {"name": "calculator", "parameters": {"expression": "2+2}}'
    out = agent.run_agent("x", chat_fn=scripted(final(broken), tool_call("calculator", expression="2+2"), final("4")))
    assert out["answer"] == "4" and out["steps"] == 3


def test_answer_without_looking_anything_up_is_sent_back_once():
    # real failure: "Meta's revenue grew 4.94%", worked out from the years 2024 and 2025
    out = agent.run_agent("How much did Meta grow?", chat_fn=scripted(final("4.94%"), final("I don't know")))
    assert out["answer"] == "I don't know" and out["steps"] == 2
