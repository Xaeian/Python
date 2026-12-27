# tests/test_cli_wifi.py

"""`xn wifi`: the networks `netsh` lists, and how each one reads on the console."""

import sys
import pytest
from xaeian.cli import wifi
from xaeian.colors import Color as c

ENGLISH = """
Profiles on interface Wi-Fi:

Group policy profiles (read only)
---------------------------------
    <None>

User profiles
-------------
    All User Profile     : Alpha
    All User Profile     : Cafe: Free
"""

POLISH = """
Profile w interfejsie Wi-Fi:

Profile zasad grupy (tylko do odczytu)
--------------------------------------
    <Brak>

Profile użytkownika
-------------------
    Profil wszystkich użytkowników : Alpha
    Profil wszystkich użytkowników : Cafe: Free
"""

@pytest.mark.parametrize("listing", [ENGLISH, POLISH], ids=["english", "polish"])
def a_heading_of_netsh_is_no_network(monkeypatch, listing):
  monkeypatch.setattr(wifi, "_run", lambda cmd: listing if cmd[-1] == "profiles" else "")
  assert [n["ssid"] for n in wifi._windows()] == ["Alpha", "Cafe: Free"]

def an_open_network_fades_beside_one_with_a_password(monkeypatch, capsys):
  networks = [{"ssid": "Alpha", "password": "secret"}, {"ssid": "Cafe", "password": None}]
  monkeypatch.setattr(wifi, "wifi_passwords", lambda: networks)
  monkeypatch.setattr(wifi.platform, "system", lambda: "Windows")
  monkeypatch.setattr(sys, "argv", ["xn wifi"])
  wifi.main()
  out = capsys.readouterr().out
  assert f"{c.CREAM}Alpha{c.END} secret\n" in out
  assert f"{c.GREY}Cafe (open){c.END}\n" in out

def a_report_is_closed_under_the_name_it_was_saved_as(monkeypatch, capsys, tmp_path):
  """`-o passwords` lands in `passwords.json`, and that is the file others must not read."""
  monkeypatch.setattr(wifi, "wifi_passwords", lambda: [{"ssid": "Alpha", "password": "secret"}])
  monkeypatch.setattr(wifi.platform, "system", lambda: "Linux")
  monkeypatch.setattr(sys, "argv", ["xn wifi", "-o", str(tmp_path / "passwords")])
  closed = []
  monkeypatch.setattr(wifi.os, "chmod", lambda path, mode: closed.append((path, mode)))
  wifi.main()
  assert (tmp_path / "passwords.json").exists()
  path, mode = closed[-1]
  assert path.endswith("passwords.json") and mode == 0o600
  assert "passwords.json" in capsys.readouterr().out
