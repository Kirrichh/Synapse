"""The policy executed and hashed by the transport must match the Syn sources."""
from scripts.build_syn_policy import ROOT, bundle


def test_admitted_policy_matches_sources():
    assert (ROOT / "agent.syn").read_text(encoding="utf-8") == bundle()
