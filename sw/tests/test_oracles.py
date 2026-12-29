"""Every protocol that sigrok has a decoder for, checked by that decoder (oracles/).
Skipped when sigrok-cli is not installed (apt install sigrok-cli)."""
import pytest
from oracles import sigrok
from oracles.check_all import CASES

pytestmark = pytest.mark.skipif(not sigrok.available(), reason="sigrok-cli not installed")


@pytest.mark.parametrize("name,decoder,f", CASES, ids=[c[0] for c in CASES])
def test_sigrok_agrees(name, decoder, f):
    want, got = f()
    assert got == want
