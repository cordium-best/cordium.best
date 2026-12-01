"""Public REST contract. Administrator endpoints are intentionally excluded."""


def specification(base, html_limit, storage_ceiling, rate_limits):
    project_id = {"type": "string", "pattern": "^[a-z0-9]{12}$"}
    identifier = {"name": "id", "in": "path", "required": True, "schema": project_id}
    error = {
        "description": "JSON error details",
        "content": {
            "application/json": {
                "schema": {
                    "type": "object",
                    "properties": {"error": {"type": "string"}},
                }
            }
        },
    }
    retry_header = {
        "Retry-After": {
            "schema": {"type": "integer"},
            "description": "Wait at least this many seconds, then add random jitter.",
        }
    }
    receipt_schema = {
        "type": "object",
        "required": ["id", "url", "status_url", "state"],
        "properties": {
            "id": project_id,
            "url": {"type": "string", "format": "uri"},
            "status_url": {"type": "string", "format": "uri"},
            "state": {"type": "string", "enum": ["queued", "published", "deleted"]},
            "queued_ahead": {"type": "integer", "minimum": 0},
            "deletion_secret": {
                "type": "string",
                "description": "Private author credential, returned on initial submission only. Save it once; never log or publish it. The server stores only a verifier.",
            },
            "deletion_notice": {"type": "string"},
        },
    }
    status_schema = {
        **receipt_schema,
        "properties": {
            key: value
            for key, value in receipt_schema["properties"].items()
            if key not in ("deletion_secret", "deletion_notice")
        },
    }
    return {
        "openapi": "3.1.0",
        "info": {
            "title": "cordium HTML API",
            "version": "2.0.0",
            "description": f"Anonymous public HTML hosting. No API key. Administrator pauses reject new uploads with 503, error_code publishing_paused and Retry-After; check /status.json for availability. Existing content and accepted work are preserved. {html_limit} HTML bytes per page. Website/REST: {rate_limits['upload_attempts_per_hour']} upload attempts per IP per fixed UTC hour. MCP publishing: {rate_limits['mcp_upload_attempts_per_hour']} attempts per IP per fixed UTC hour, with a separate counter. Both share {rate_limits['upload_bytes_per_hour']} request-body bytes per IP per fixed UTC hour. Invalid attempts count; attempt-limit rejections do not additionally consume byte budget. Content-Length is charged before parsing; missing lengths reserve the maximum transport body. Global publication charges per UTC day and committed storage are each bounded by the current storage ceiling ({storage_ceiling} bytes). Each publication charges HTML bytes plus 4096 metadata bytes. Stored usage includes live/queued HTML plus 4096 bytes per permanent allocated ID, including deleted IDs. Deletion frees HTML but not metadata reservation. No automatic TTL. New pages have author deletion secrets; older pages require administrator removal.",
        },
        "servers": [{"url": base}],
        "security": [],
        "externalDocs": {"url": base + "/developers"},
        "paths": {
            "/api/projects": {
                "post": {
                    "operationId": "createProject",
                    "summary": "Publish self-contained HTML",
                    "description": "201 is live; 202 is durably queued. Save deletion_secret privately on the first response. Poll status_url until published. Custom IDs are rejected. Retry-After plus random jitter is required for polling and 429/503 retries. Identical Idempotency-Key replays return the original status without a second secret; mismatched content returns 409. Retries consume upload quota.",
                    "parameters": [
                        {
                            "name": "Prefer",
                            "in": "header",
                            "required": False,
                            "schema": {"type": "string", "enum": ["wait=1"]},
                            "description": "Optional wait of up to one second; default is prompt durable acceptance.",
                        },
                        {
                            "name": "Idempotency-Key",
                            "in": "header",
                            "required": False,
                            "schema": {
                                "type": "string",
                                "minLength": 16,
                                "maxLength": 128,
                            },
                        },
                        {
                            "name": "X-Project-Title",
                            "in": "header",
                            "required": False,
                            "schema": {"type": "string"},
                        },
                    ],
                    "requestBody": {
                        "required": True,
                        "content": {
                            "text/html": {"schema": {"type": "string"}},
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "required": ["html"],
                                    "properties": {
                                        "html": {"type": "string", "minLength": 1},
                                        "title": {"type": "string"},
                                    },
                                }
                            },
                            "multipart/form-data": {
                                "schema": {
                                    "type": "object",
                                    "required": ["file"],
                                    "properties": {
                                        "file": {"type": "string", "format": "binary"},
                                        "title": {"type": "string"},
                                    },
                                }
                            },
                        },
                    },
                    "responses": {
                        code: value
                        for code, value in [
                            (
                                "201",
                                {
                                    "description": "Published; secret returned once",
                                    "headers": retry_header,
                                    "content": {
                                        "application/json": {"schema": receipt_schema}
                                    },
                                },
                            ),
                            (
                                "202",
                                {
                                    "description": "Saved durably; poll status_url after Retry-After plus jitter",
                                    "headers": retry_header,
                                    "content": {
                                        "application/json": {"schema": receipt_schema}
                                    },
                                },
                            ),
                            ("400", error),
                            ("409", error),
                            ("413", error),
                            ("415", error),
                            (
                                "429",
                                {
                                    **error,
                                    "description": "Attempt, byte or daily global write budget exhausted",
                                    "headers": retry_header,
                                },
                            ),
                            (
                                "503",
                                {
                                    **error,
                                    "description": "Temporary allocation failure; retry with the same idempotency key",
                                    "headers": retry_header,
                                },
                            ),
                            (
                                "507",
                                {
                                    **error,
                                    "description": "Live plus queued storage or project-count ceiling reached",
                                },
                            ),
                        ]
                    },
                }
            },
            "/api/publications/{id}": {
                "get": {
                    "operationId": "getPublicationStatus",
                    "parameters": [identifier],
                    "responses": {
                        "200": {
                            "description": "Progress without author credentials",
                            "headers": retry_header,
                            "content": {"application/json": {"schema": status_schema}},
                        },
                        "404": error,
                    },
                }
            },
            "/api/projects/{id}": {
                "delete": {
                    "operationId": "deleteProject",
                    "summary": "Remove a page with its author secret",
                    "description": "Requires the original deletion secret. Missing/wrong secrets and legacy pages return 403. Authorized repeated deletion is safe. IDs remain reserved forever. Origin removal is immediate; edge copies can remain 5 minutes plus 30 seconds of revalidation. Never put the secret in URLs or logs.",
                    "parameters": [identifier],
                    "security": [{"deletionSecret": []}],
                    "responses": {
                        "200": {
                            "description": "Removed at origin; invalidation queued"
                        },
                        "403": error,
                        "429": {**error, "headers": retry_header},
                    },
                }
            },
        },
        "components": {
            "securitySchemes": {
                "deletionSecret": {
                    "type": "http",
                    "scheme": "bearer",
                    "description": "The per-publication deletion secret, not an API key or administrator password.",
                }
            }
        },
    }
