import json

from moto import mock_aws

from awsr.cli import main


def test_list_json(capsys):
    assert main(["list", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert {"dev-admin", "team-admin", "prod-readonly"} <= {p["name"] for p in data}


def test_list_filter(capsys):
    main(["list", "prod"])
    out = capsys.readouterr().out
    assert "prod-readonly" in out and "dev-admin" not in out


@mock_aws
def test_assume_export_prints_only_shell_lines(capsys):
    assert main(["assume", "team-admin", "--export"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("unset ")
    assert all(line.startswith(("export ", ": '")) for line in out[1:])
    # The note says AWSR_* are the tool's own, just before them
    note = out.index(next(line for line in out if line.startswith(": 'AWSR_PROFILE")))
    assert out[note + 1].startswith("export AWSR_PROFILE=")
    assert any(line.startswith("export AWS_SESSION_TOKEN=") for line in out)


@mock_aws
def test_assume_default_output_hides_secrets(capsys):
    assert main(["assume", "team-admin"]) == 0
    out = capsys.readouterr().out
    assert "assumed-role/team-admin" in out and "****" in out
    assert "SecretAccessKey" not in out and "AWS_SECRET" not in out


@mock_aws
def test_assume_json_is_credential_process_format(capsys):
    main(["assume", "team-admin", "--json"])
    d = json.loads(capsys.readouterr().out)
    assert d["Version"] == 1 and d["AccessKeyId"].startswith("ASIA")


def test_unknown_profile_is_exit_code_2(capsys):
    assert main(["assume", "nope"]) == 2
    assert "no profile named" in capsys.readouterr().err


@mock_aws
def test_whoami_json_for_a_profile(capsys):
    assert main(["whoami", "--profile", "team-admin", "--json"]) == 0
    d = json.loads(capsys.readouterr().out)
    assert d["Profile"] == "team-admin" and d["SecondsLeft"] > 0
