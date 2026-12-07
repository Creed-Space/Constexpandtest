import logging
from typing import Any, Dict, Optional
from urllib.parse import quote

import httpx


class MCPService:
    """Service for interacting with MCP registry endpoints."""

    def __init__(self, mcp_registry_url: str, api_key: Optional[str] = None):
        self.mcp_registry_url = mcp_registry_url.rstrip("/")
        self.api_key = api_key
        self.headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}

    async def register_constitution(
        self, constitution_id: str, constitution_text: str, metadata: Dict[str, Any]
    ) -> bool:
        try:
            payload = {
                "constitution_id": constitution_id,
                "text": constitution_text,
                "metadata": metadata,
            }
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.post(
                    f"{self.mcp_registry_url}/register",
                    json=payload,
                    headers=self.headers,
                )
                if response.status_code == 200:
                    logging.info(
                        "Registered constitution %s with MCP", constitution_id
                    )
                    return True
                logging.error(
                    "Failed to register constitution %s: %s",
                    constitution_id,
                    response.text,
                )
                return False
        except Exception as exc:
            logging.error(
                "Error registering constitution %s with MCP: %s", constitution_id, exc
            )
            return False

    async def check_status(self, constitution_id: str) -> Dict[str, Any]:
        safe_id = quote(constitution_id, safe="")
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.get(
                    f"{self.mcp_registry_url}/status/{safe_id}",
                    headers=self.headers,
                )
                if response.status_code == 200:
                    return response.json()
                return {"status": "error", "message": response.text}
        except Exception as exc:
            logging.error("Error checking status for %s: %s", constitution_id, exc)
            return {"status": "error", "message": str(exc)}

    async def get_usage_metrics(self, constitution_id: str) -> Dict[str, Any]:
        safe_id = quote(constitution_id, safe="")
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.get(
                    f"{self.mcp_registry_url}/metrics/{safe_id}",
                    headers=self.headers,
                )
                if response.status_code == 200:
                    return response.json()
                return {"status": "error", "message": response.text}
        except Exception as exc:
            logging.error("Error getting metrics for %s: %s", constitution_id, exc)
            return {"status": "error", "message": str(exc)}
