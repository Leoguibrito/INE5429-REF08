#!/usr/bin/env python3
"""Exercise a running Mini-CIC API and save credential-free HTTP evidence."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from importlib.metadata import version
import json
from pathlib import Path
import sys

import httpx


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8001")
    parser.add_argument("--credentials", type=Path, default=Path(".secrets/credentials.json"))
    parser.add_argument("--output", type=Path, default=Path("evidencias/parcial3/demo.json"))
    args = parser.parse_args()

    evidence = {
        "executado_em_utc": datetime.now(timezone.utc).isoformat(),
        "cliente": "HTTPX",
        "versao_httpx": version("httpx"),
        "base_url": args.base_url.rstrip("/"),
        "comando": "python scripts/demo.py --base-url <base_url> --credentials <arquivo-local> --output <evidencia-json>",
        "dados": "Exclusivamente sintéticos; termos de busca omitidos no registro da requisição.",
        "requests": [],
        "sucesso": False,
    }
    tokens: dict[str, str] = {}
    try:
        tokens = json.loads(args.credentials.read_text(encoding="utf-8"))
        if not isinstance(tokens, dict) or not all(isinstance(tokens.get(role), str) and tokens[role] for role in ["consulta", "auditoria"]):
            raise ValueError("O arquivo local deve conter tokens consulta e auditoria.")

        with httpx.Client(base_url=args.base_url.rstrip("/"), timeout=15.0, trust_env=False) as client:
            def request(label, path, expected, *, role="consulta", params=None, invalid=False):
                token = "invalid-demo-token" if invalid else tokens.get(role)
                headers = {"Authorization": f"Bearer {token}"} if token else {}
                response = client.get(path, params=params, headers=headers)
                try:
                    body = response.json()
                except ValueError:
                    body = {"erro": "Resposta não JSON omitida."}
                visible_params = {key: "[termo sintético omitido]" if key == "termo" else value for key, value in (params or {}).items()}
                evidence["requests"].append({
                    "caso": label,
                    "metodo": "GET",
                    "caminho": path,
                    "parametros": visible_params,
                    "perfil": "invalido" if invalid else role or "sem_credencial",
                    "status_esperado": expected,
                    "status_observado": response.status_code,
                    "request_id": response.headers.get("X-Request-ID"),
                    "resposta": body,
                })
                if response.status_code != expected:
                    raise RuntimeError(f"Caso {label}: esperado {expected}, observado {response.status_code}.")
                return body

            request("processo_ativo", "/health/live", 200, role=None)
            request("banco_pronto", "/health/ready", 200, role=None)
            request("listagem_paginada", "/api/v1/atos", 200, params={"limit": 2})
            search = request("busca_exata_homonimos", "/api/v1/busca", 200, params={"termo": "José da Silva", "modo": "exata"})
            if len(search["items"]) != 2 or len({item["pessoa_id"] for item in search["items"]}) != 2:
                raise RuntimeError("A busca deve preservar os dois homônimos do perfil de demonstração.")
            act_id = search["items"][0]["ato_ids"][0]
            request("detalhe_ato", f"/api/v1/atos/{act_id}", 200)
            request("eventos_do_ato", f"/api/v1/atos/{act_id}/eventos", 200)
            request("sem_credencial", "/api/v1/atos", 401, role=None)
            request("credencial_invalida", "/api/v1/atos", 401, invalid=True)
            request("papel_incompativel", "/api/v1/atos", 403, role="auditoria")
            request("ato_inexistente", "/api/v1/atos/SYN-ATO-999999", 404)
            request("paginacao_invalida", "/api/v1/atos", 422, params={"limit": 51})
            request("busca_aproximada", "/api/v1/busca", 200, params={"termo": "José da Silva", "modo": "aproximada"})
            request("leitura_auditoria", "/api/v1/auditoria", 200, role="auditoria", params={"limit": 2})
            request("auditoria_papel_incompativel", "/api/v1/auditoria", 403)
        evidence["sucesso"] = True
    except (OSError, ValueError, KeyError, IndexError, RuntimeError, httpx.HTTPError) as exc:
        # Exception text may contain URLs or authentication values; retain only its class.
        evidence["erro"] = type(exc).__name__
    finally:
        output = json.dumps(evidence, ensure_ascii=False, indent=2)
        for token in tokens.values() if isinstance(tokens, dict) else []:
            if isinstance(token, str) and token:
                output = output.replace(token, "[credencial omitida]")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(output + "\n", encoding="utf-8")

    if evidence["sucesso"]:
        print(f"Demonstração aprovada: {len(evidence['requests'])} requisições; evidência em {args.output}.")
        return 0
    print(f"Demonstração incompleta; consulte os estados observados em {args.output}.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
