from awsr.core.profiles import classify_env, load_profiles, matches, parse_role_arn


def by_name():
    return {p.name: p for p in load_profiles()}


def test_kinds_accounts_and_roles():
    p = by_name()
    assert p["dev-admin"].kind == "sso"
    assert (p["dev-admin"].account, p["dev-admin"].role) == ("111122223333", "AdministratorAccess")
    assert p["dev-admin"].sso_start_url == "https://acme.awsapps.com/start"
    assert p["team-admin"].kind == "assume" and p["team-admin"].role == "team-admin"
    assert p["tooling"].kind == "process"
    assert p["team-readonly"].kind == "base"


def test_environment_from_name_or_awsr_env():
    p = by_name()
    assert p["prod-readonly"].env == "prod"
    assert p["dev-admin"].env == "dev"
    assert p["team-admin"].env == "staging"  # awsr_env wins over the name
    assert classify_env("billing") == "other"
    assert classify_env("production-eu") == "prod"
    assert classify_env("product-team") == "other"  # "product" is not "prod"


def test_sorted_with_production_first():
    assert load_profiles()[0].env == "prod"


def test_role_chain_is_detected():
    p = by_name()
    assert p["team-admin"].chain == ["team-admin", "team-readonly"] and not p["team-admin"].chained
    assert p["prod-deployer"].chain == ["prod-deployer", "team-admin", "team-readonly"]
    assert p["prod-deployer"].chained


def test_role_arn_parsing():
    assert parse_role_arn("arn:aws:iam::111122223333:role/path/to/deployer") == ("111122223333", "deployer")
    assert parse_role_arn("not an arn") == (None, None)


def test_search_matches_every_word():
    p = by_name()["prod-readonly"]
    assert matches(p, "prod read")
    assert matches(p, "444455556666")
    assert not matches(p, "prod admin")
