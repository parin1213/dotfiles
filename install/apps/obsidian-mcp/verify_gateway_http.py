"""HTTP経由の本人制限を確認する。GitHub APIだけを公開プロフィールのfixtureに置き換える。"""

import argparse
import base64
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

import httpx2
from cryptography.fernet import Fernet
from fastmcp.server.auth.providers.github import GitHubProvider, GitHubTokenVerifier
from starlette.testclient import TestClient

sys.path.insert(0, str(Path(__file__).parent / "gateway"))
from gateway.gateway import build_gateway


def main(protocol_version=None, image=None):
    # GitHub公式API users/parin1213 と users/octocat の公開値を2026-10-31に確認。
    profiles = {
        "dummy-owner": {"id": 1243997, "login": "parin1213"},
        "dummy-other": {"id": 583231, "login": "octocat"},
    }

    def github_api(request):
        identity = profiles.get(request.headers.get("authorization", "").removeprefix("Bearer "))
        if identity is None:
            return httpx2.Response(401)
        if request.url.path == "/user":
            return httpx2.Response(200, json=identity)
        return httpx2.Response(200, json=[], headers={"X-OAuth-Scopes": "read:user"})

    github_client = httpx2.AsyncClient(transport=httpx2.MockTransport(github_api))
    verifier = GitHubTokenVerifier(required_scopes=["read:user"], http_client=github_client)

    async def verify_dummy_token(self, token):
        return await verifier.verify_token(token)

    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        for name, value in (
            ("github-client-secret", "dummy-client-secret"),
            ("jwt-signing-key", "dummy-signing-key-not-production-long-value"),
            ("storage-encryption-key", Fernet.generate_key().decode()),
        ):
            (root / name).write_text(value)
        os.environ["CREDENTIALS_DIRECTORY"] = str(root)
        config = root / "config.toml"
        config.write_text('base_url="https://example.test"\ngithub_client_id="dummy-client"\ngithub_user_id=1243997\n')
        gateway = build_gateway(config, storage_dir=root / "store")
        with patch.object(GitHubProvider, "load_access_token", verify_dummy_token):
            with TestClient(gateway.http_app(stateless_http=True, json_response=True), base_url="https://example.test") as client:
                def request(token, method, params=None):
                    headers = {"Accept": "application/json, text/event-stream"}
                    if protocol_version:
                        headers["MCP-Protocol-Version"] = protocol_version
                        headers["mcp-method"] = method
                        if params and "name" in params:
                            headers["mcp-name"] = params["name"]
                        params = dict(params or {}, _meta={
                            "io.modelcontextprotocol/protocolVersion": protocol_version,
                            "io.modelcontextprotocol/clientCapabilities": {},
                        })
                    if token:
                        headers["Authorization"] = "Bearer " + token
                    return client.post("/mcp", headers=headers, json={
                        "jsonrpc": "2.0", "id": 1, "method": method, "params": params or {},
                    })

                assert request(None, "tools/list").status_code == 401
                assert request("dummy-invalid", "tools/list").status_code == 401
                owner = request("dummy-owner", "tools/list")
                assert owner.status_code == 200, owner.text
                names = {tool["name"] for tool in owner.json()["result"]["tools"]}
                assert {"search", "fetch", "create_note", "health_status", "health_day", "health_record",
                        "read", "search_context", "replace", "links", "backlinks", "properties",
                        "read_attachment", "create_attachment", "sync"} <= names, names
                sync = next(t for t in owner.json()["result"]["tools"] if t["name"] == "sync")
                assert not sync["annotations"]["readOnlyHint"] and not sync["inputSchema"]["properties"]
                upload = next(t for t in owner.json()["result"]["tools"] if t["name"] == "create_attachment")
                assert upload["_meta"]["openai/fileParams"] == ["file"]
                assert not upload["annotations"]["readOnlyHint"]
                if image:
                    result = request("dummy-owner", "tools/call", {
                        "name": "read_attachment", "arguments": {"path": image},
                    }).json()["result"]
                    assert not result.get("isError")
                    block = result["content"][0]
                    assert block["type"] == "image" and block["mimeType"].startswith("image/")
                    data = base64.b64decode(block["data"], validate=True)
                    assert data
                    print("認証入口で画像取得を確認", block["mimeType"], len(data), "バイト")
                other = request("dummy-other", "tools/list")
                assert other.json()["result"]["tools"] == [], other.text
                denied = request("dummy-other", "tools/call", {
                    "name": "search", "arguments": {"query": "gateway-verification-no-match-20261031"},
                }).json()
                assert "error" in denied or denied.get("result", {}).get("isError"), denied
                denied_image = request("dummy-other", "tools/call", {
                    "name": "read_attachment", "arguments": {"path": "Attachments/確認.png"},
                }).json()
                assert "error" in denied_image or denied_image.get("result", {}).get("isError")
                allowed = request("dummy-owner", "tools/call", {
                    "name": "search", "arguments": {"query": "gateway-verification-no-match-20261031"},
                }).json()
                assert "error" not in allowed and not allowed.get("result", {}).get("isError"), allowed
                denied_health = request("dummy-other", "tools/call", {
                    "name": "health_status", "arguments": {},
                }).json()
                assert "error" in denied_health or denied_health.get("result", {}).get("isError"), denied_health
                allowed_health = request("dummy-owner", "tools/call", {
                    "name": "health_status", "arguments": {},
                }).json()
                assert "error" not in allowed_health and not allowed_health.get("result", {}).get("isError"), allowed_health
    print("HTTP本人: 検索・健康状態取得成功 / 別人: 一覧非表示・健康ツール実行拒否 / 未認証と無効トークン: 401")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--image", help="読み取りを検証するVault内の画像パス")
    args = parser.parse_args()
    main(image=args.image)
    main("2026-07-28", image=args.image)
