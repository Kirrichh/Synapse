"""Public numeric contracts across the interpreter, compiler, replay and durable mode."""
import json
import math
import subprocess
import sys
from fractions import Fraction

import pytest

from synapse import CognitiveCompiler, CognitiveVM, Interpreter, compile_to_ast, run
from synapse.cvm import OutOfEnergy
from synapse.durable_profile import validate_cognitive_program
from synapse.golden_replay import record_source, replay_mock_artifact
from synapse.interpreter import FuelExhaustedError
from synapse.pure_operations import PURE_OPERATIONS as ops
from synapse.syn_action import run_syn


@pytest.mark.parametrize("expr,expected", [
    ("vadd([1,-3],[2,4])", "[3, 1]"),
    ("vsub([2,4],[1,8])", "[1, -4]"),
    ("vmul([1,2],[4,-3])", "[4, -6]"),
    ("scale([3,5],-2)", "[-6, -10]"),
    ("dot([1,2],[3,4])", "11"),
    ("norm([3,4])", "5.0"),
    ("distance([1,2],[4,6])", "5.0"),
    ("cosine([1,0],[-1,0])", "-1.0"),
    ("normalize([3,4])", "[0.6, 0.8]"),
    ("clip([-2,1,7],0,4)", "[0, 1, 4]"),
    ("argmax([1,8,8])", "1"),
    ("argmin([2,1,1])", "1"),
    ("variance([1,3])", "1.0"),
    ("covariance([1,3],[6,2])", "-2.0"),
    ("correlation([1,2,3],[1,0,1])", "0.0"),
    ("softmax([1000,1000])", "[0.5, 0.5]"),
    ("entropy([0.5,0,0.5])", "1.0"),
    ("transpose([[1,2],[3,4],[5,6]])", "[[1, 3, 5], [2, 4, 6]]"),
    ("matmul([[1,2],[3,4]],[[0,1],[2,0]])", "[[4, 1], [8, 3]]"),
    ("matrix_rank([[0,1,1],[1,2,0],[2,4,0]])", "2"),
    ("solve_exact([[0,2],[3,0]],[1,-1])", "[[-1, 3], [1, 2]]"),
    ("least_squares([[1,0],[1,1],[1,2]],[1,2,4])", "[[5, 6], [3, 2]]"),
])
def test_routes(expr, expected):
    src = f"print({expr})"
    tree = compile_to_ast(src)
    validate_cognitive_program(tree)
    interp = Interpreter()
    assert run(src, interp) == expected
    assert not interp.execution_history
    assert CognitiveVM(CognitiveCompiler().compile(tree)).run()["output"] == [expected]


@pytest.mark.parametrize("name,args", [
    ("vadd", ([1], [1, 2])), ("vmul", ([1], [True])), ("scale", ([1], False)),
    ("dot", ([], [])), ("normalize", ([0, 0],)), ("cosine", ([0], [1])),
    ("norm", ([math.inf],)), ("argmin", ([math.nan],)), ("clip", ([1], 2, 1)),
    ("entropy", ([-1, 2],)), ("entropy", ([0.1, 0.1],)), ("correlation", ([0,0], [1,2])),
    ("transpose", ([[1],[1,2]],)), ("matrix_rank", ([[1.0]],)), ("matrix_rank", ([[2**48]],)),
    ("matmul", ([[1,2]], [[3]])), ("solve_exact", ([[1,2]], [3])),
    ("solve_exact", ([[1,2],[2,4]], [3,6])), ("least_squares", ([[1],[2]], [0])),
    ("least_squares", ([[1,2]], [1])), ("least_squares", ([[1]], [True])),
    ("norm", ([0]*4097,)), ("matrix_rank", ([[1]*33],)), ("transpose", ([[1]]*33,)),
    ("dot", ([1 << 4096], [0])), ("vmul", ([1 << 4095], [2])),
    ("vadd", ([1e308], [1e308])), ("argmax", ("abc",)),
])
def test_domain(name, args):
    with pytest.raises((TypeError, ValueError, OverflowError)):
        ops[name](*args)


def test_precision_and_order():
    assert ops["dot"]([1e16, 1.0, -1e16], [1,1,1]) == 1.0
    assert ops["dot"]([1e308, 1e308, 1.0], [2,-2,3]) == 3.0
    assert ops["dot"]([2**100,1], [2**100,1]) == 2**200+1
    assert ops["normalize"]([5e-324, 0]) == [1, 0]
    assert ops["cosine"]([1e308,1e308],[1,1]) == pytest.approx(1.0)
    assert ops["correlation"]([3,4,5],[2,1,0]) == pytest.approx(-1)
    assert ops["softmax"]([0,1])[1] == pytest.approx(math.e/(1+math.e))
    assert ops["entropy"]([0.25, 0.25, 0.5]) == 1.5


def test_exact_pivot_and_residual():
    m = (1 << 46)
    a = [[m,m+1],[m-1,m]]
    assert ops["matrix_rank"](a) == 2
    x = [Fraction(*p) for p in ops["solve_exact"](a,[3,2])]
    assert [sum(t*u for t,u in zip(row,x)) for row in a] == [3,2]
    assert a[1] == [m-1,m]


def test_fuel_and_vm_gas():
    for src in ["dot([1,2],[3,4])","let f = dot f([1,2],[3,4])"]:
        with pytest.raises(FuelExhaustedError):
            run(src,Interpreter(loop_fuel_limit=1))
    with pytest.raises(FuelExhaustedError):
        run("matmul([[1,2]],[[1,2],[3,4]])",Interpreter(loop_fuel_limit=3))
    vm = CognitiveVM(CognitiveCompiler().compile(compile_to_ast("print(dot([1,2],[2,3]))")))
    while vm.program.instructions[vm.state.ip].op != "CALL_HOST":
        vm.step()
    from synapse.cvm import GAS_COSTS
    vm.state.gas_remaining = GAS_COSTS.get("CALL_HOST",1)+1
    ip = vm.state.ip
    with pytest.raises(OutOfEnergy):
        vm.step()
    assert vm.state.ip == ip
    vm.state.gas_remaining += 1
    vm.step()
    assert vm.state.stack[-1] == 8 and vm.state.gas_remaining == 0


def test_replay_durable_and_isolation(tmp_path):
    source = "let x=0 integrate x { x=dot([1,2],[3,4]) } on fail rollback print(x)"
    assert run(source) == "11"
    record_source(source,tmp_path/"replay")
    assert replay_mock_artifact(tmp_path/"replay").drift == 0
    program=tmp_path/"numbers.syn"
    program.write_text("print(vmul([2,3],[4,5]))")
    cli=subprocess.run([sys.executable,"-B","-m","synapse","run",str(program),"--durable",
                        "--state-dir",str(tmp_path),"--run-id","num"],text=True,capture_output=True,check=True)
    assert json.loads(cli.stdout)["output_delta"] == ["[8, 15]"]
    assert run_syn("print(dot([2,3],[4,5]))") == "23"
