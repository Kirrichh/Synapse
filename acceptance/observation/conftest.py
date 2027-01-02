"""Generate disposable, strictly local recordings using the normal durable runner."""
import io
import json

import pytest

from synapse import application, cli


@pytest.fixture
def debug():
    def invoke(*args, expected=0):
        out, err = io.StringIO(), io.StringIO()
        status = cli.run_debug_cli(list(map(str, args)), stdout=out, stderr=err)
        assert status == expected, (out.getvalue()[:1000], err.getvalue())
        assert not (out.getvalue() and err.getvalue())
        return json.loads(out.getvalue() or err.getvalue())
    return invoke


@pytest.fixture
def durable(tmp_path):
    def record(source, name="run", *, inputs=None, observer=None, status=0):
        program = tmp_path / (name + ".syn")
        program.write_text(source, encoding="utf-8")
        request = application.DurableRunRequest(program, tmp_path, name, input_from_stdin=inputs is not None,
                                                observation=observer)
        result = application.execute_durable_run(request, stdin=io.StringIO(json.dumps(inputs)))
        assert result.exit_code == status, result
        return tmp_path / (name + ".json")
    return record
