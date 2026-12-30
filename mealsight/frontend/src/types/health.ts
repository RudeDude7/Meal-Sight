// Mirrors mealsight/api/health.py's own build_health_report return shape.

export interface McpServerHealth {
  status: 'up' | 'down' | 'starting' | 'failed'
  tool_count?: number
  missing_tools?: string[]
  detail?: string
}

export interface ProviderHealth {
  status: 'up' | 'down' | 'unknown'
  detail?: string
}

export interface RecipeDatabaseHealth {
  status: 'up' | 'down' | 'starting' | 'failed'
  recipe_count?: number
  detail?: string
}

/** GET /health's own response — 503 (same body shape) when anything is down. */
export interface HealthReport {
  /**
   * 'starting': the process is up and its MCP servers are still starting in the background (HTTP 200, so a platform
   * health check does not restart it). 'failed': they never came up (HTTP 503).
   */
  status: 'healthy' | 'degraded' | 'starting' | 'failed'
  startup?: {
    state: 'starting' | 'ready' | 'failed'
    elapsed_seconds: number
    attempt: number
    max_attempts: number
    last_error?: string
  }
  mcp_servers: Record<string, McpServerHealth>
  providers: {
    mistral: ProviderHealth
    groq: ProviderHealth
  }
  recipe_database: RecipeDatabaseHealth
  /** What a visitor should know before waiting: derived server-side from the live limiter and sessions. */
  demo?: {
    active_runs: number
    seconds_between_requests: number | null
    /** Requests the provider accepts in a minute (a burst up to this goes straight through). */
    requests_per_minute?: number | null
  }
}
