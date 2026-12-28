import dropbox


def run_oauth_flow(app_key: str, input_fn=input, print_fn=print) -> str:
    flow = dropbox.DropboxOAuth2FlowNoRedirect(app_key, use_pkce=True, token_access_type="offline")
    print_fn(f"1) 브라우저에서 열어 승인하세요:\n   {flow.start()}")
    print_fn("2) 표시된 인증 코드를 붙여넣으세요.")
    code = input_fn("인증 코드: ").strip()
    return flow.finish(code).refresh_token


def make_client(creds: dict, namespace: str = "home") -> "dropbox.Dropbox":
    """namespace="home": 계정 홈(실제 문서가 있는 곳), "team": 팀 공유 공간 루트."""
    dbx = dropbox.Dropbox(oauth2_refresh_token=creds["refresh_token"], app_key=creds["app_key"])
    if namespace == "team":
        ns = dbx.users_get_current_account().root_info.root_namespace_id
        dbx = dbx.with_path_root(dropbox.common.PathRoot.root(ns))
    return dbx


# 팀 관리자 API(Business): 팀 스코프 토큰으로 각 멤버 계정의 파일을 as_user 로 직접 읽는다 —
# 부서별 폴더 공유(팀 정책상 막힐 수 있음) 없이 전 부서를 스캔한다.

def make_team_client(creds: dict) -> "dropbox.DropboxTeam":
    return dropbox.DropboxTeam(
        oauth2_refresh_token=creds["refresh_token"], app_key=creds["app_key"])


def list_team_members(team: "dropbox.DropboxTeam") -> list[dict]:
    res = team.team_members_list_v2()
    raw = list(res.members)
    while res.has_more:
        res = team.team_members_list_continue_v2(res.cursor)
        raw += res.members
    return [{
        "member_id": m.profile.team_member_id,
        "email": m.profile.email,
        "name": m.profile.name.display_name if getattr(m.profile, "name", None) else "",
        "status": getattr(getattr(m.profile, "status", None), "_tag", "?"),
    } for m in raw]


def find_member(team: "dropbox.DropboxTeam", *, email: str | None = None,
                name: str | None = None) -> dict:
    """이메일(정확·대소문자 무시) 또는 이름(부분 일치)으로 1명. 0명·2명 이상이면 ValueError."""
    if not email and not name:
        raise ValueError("email 또는 name 중 하나는 지정해야 합니다")
    hits = [m for m in list_team_members(team)
            if (email and m["email"].lower() == email.lower())
            or (name and not email and name in m["name"])]
    if not hits:
        raise ValueError(f"팀 멤버를 찾을 수 없습니다: email={email!r} name={name!r}")
    if len(hits) > 1:
        raise ValueError(
            f"이름 '{name}' 에 {len(hits)}명이 매칭됩니다 — 이메일로 지정하세요: "
            f"{[h['email'] for h in hits]}")
    return hits[0]


def member_client(team: "dropbox.DropboxTeam", member_id: str) -> "dropbox.Dropbox":
    return team.as_user(member_id)
