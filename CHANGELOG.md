# AISBF Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- **Claude and Codex CLIs on your own computer (bridge mode)**: the `claude` and `codex` providers can run their CLI on the user's machine via the new `aisbf-bridge` client (`aisbf-bridge claude|codex`). It uses that machine's own subscription login and connects outbound to AISBF over the CoderAI WSS broker. Choose this per provider under "Where Claude/Codex runs" (`<type>_config.bridge_mode`). Each request runs as its own CLI subprocess, with a configurable parallelism cap. See `docs/cli-bridge.md`.
- **Codex CLI mode on the server** (`codex_config.use_cli_mode`, shown when `codex` is on PATH): OAuth2 requests go through `codex exec --json` with a private `CODEX_HOME` per request. Refresh tokens the CLI rotates are saved back to AISBF.
- **Tool calling through the codex CLI**, using the same MCP shim as the claude CLI.
- **Free endpoint catalog**: the add-provider form (admin and user) offers presets for free OpenAI-compatible LLM APIs from the public Free-LLM list, filling in type, endpoint, models and RPM limit. `GET /dashboard/api/free-catalog`.

### Changed
- The Claude CLI subprocess runner and its MCP shim moved to the stdlib-only `aisbf_bridge` package, which the server and the bridge share.
- Broker performance: `touch()` refreshes the shared cache at most every 5 s per session instead of on every streamed chunk. A session owned by this node is resolved without a cache read. Request metrics are written off the event loop.

## [0.99.57] - 2026-04-23

### Added
- **Claude CLI Mode** (`aisbf/cli_mode.py`, `aisbf/providers/claude.py`)
  - At startup, AISBF checks for the `claude` binary in PATH via `shutil.which`; if found, CLI proxy mode is enabled globally
  - New `ClaudeCliSessionManager` class manages per-user isolated temporary config directories (`CLAUDE_CONFIG_DIR`) containing `settings.json` (onboarding bypass) and `.credentials.json`
  - Session directories are reused across requests and automatically cleaned up after 10 minutes of idle time; the background cleanup task runs every 60 seconds
  - Each request spawns a dedicated `asyncio.create_subprocess_exec` subprocess running `claude -p --input-format stream-json --output-format stream-json --tools "" --dangerously-skip-permissions --no-session-persistence --verbose --model <model>`; multiple parallel requests are fully non-blocking
  - Streaming output is parsed from the CLI's `stream-json` format and re-emitted as OpenAI-compatible SSE chunks
  - Non-streaming requests collect all `text_delta` events and return a standard `chat.completion` response
  - Messages are converted to a flat text prompt (system instructions as prefix, then `Human:`/`Assistant:` turns) — no Anthropic billing-header injection needed in CLI mode
  - CLI mode falls through gracefully to HTTP API mode if no CLI credentials are configured for the requesting user

- **"Use Claude CLI mode" checkbox** (provider configuration UI)
  - New `claude_config.use_cli_mode` boolean field in the Claude provider configuration
  - When checked, AISBF derives CLI credentials automatically from the user's existing OAuth2 tokens already stored in AISBF, converting them to the `claudeAiOauth` schema expected by the CLI (`expires_at` seconds → `expiresAt` milliseconds, `scope` string → `scopes` list)
  - No separate file upload required when OAuth2 authentication has already been completed
  - Available in both admin (`providers.html`) and user (`user_providers.html`) provider configuration pages, shown only when the `claude` binary is detected at startup

- **Explicit CLI credentials file upload**
  - Users can upload their own `~/.claude/.credentials.json` to use a specific Claude account independently of their AISBF OAuth2 session
  - Uploaded file takes priority over OAuth2-derived credentials
  - Admin: file path saved in `providers.json` under `claude_config.cli_credentials_file`
  - Database users (all roles): credentials JSON content stored in `user_oauth2_credentials` with `auth_type='claude_cli_credentials'`; temp file removed after content is persisted to DB

- **`ClaudeProviderHandler._oauth_tokens_to_cli_credentials()`** static method
  - Converts AISBF's internal OAuth2 token dict to the `claudeAiOauth` credentials schema used by the Claude CLI
  - Handles missing `scope` by defaulting to the standard five-scope set: `user:inference`, `user:file_upload`, `user:profile`, `user:mcp_servers`, `user:sessions:claude_code`

### Changed
- **Claude provider warning notices** updated in both `providers.html` and `user_providers.html`
  - Warning now explicitly scopes the "unofficial client" risk to HTTP API / OAuth2 mode
  - Added a green ✅ note clarifying that CLI mode uses the official `claude -p` interface, which is the intended programmatic use of the Anthropic CLI and is permitted by Claude's terms of service

## [0.99.49] - 2026-04-21

### Added
- **Unified Wallet System**
  - Fiat wallet per user with configurable currency
  - Top-up support via Crypto (BTC, ETH, USDT, USDC), PayPal, Stripe
  - Fixed amount presets: 10, 15, 20, 50, 100 + custom amounts
  - Auto top-up with threshold triggers for Stripe
  - Complete transaction history and audit trail
  - Subscription renewal integration with wallet deduction
  - Wallet API endpoints for balance, top-up, transactions
  - Dashboard wallet management interface

- **Documentation Reorganization**
  - Moved donations to top of README for better visibility
  - Streamlined README to focus on user essentials
  - Comprehensive DOCUMENTATION.md with wallet system details
  - Updated project structure and directory tree
  - Fixed examples and removed duplications
  - Clarified token access patterns (global vs user tokens)

### Changed
- Updated all version numbers to 0.99.49
- Added wallet package to pyproject.toml

## [0.99.26] - 2026-04-16

### Added
- **User Dashboard Subscription Section**
  - Added subscription information display at bottom of user dashboard
  - Shows current plan/tier with pricing details
  - Displays subscription status and renewal date
  - Conditional "Add Payment Method" button (only shown when no payment methods exist)
  - Links directly to billing page for payment method management

- **PayPal OAuth 2.0 Integration** (Complete)
  - Full OAuth 2.0 authentication flow for PayPal account connection
  - CSRF protection with state token generation and validation
  - Authorization code exchange for access token
  - User information retrieval from PayPal API (email, user ID, name)
  - Duplicate account detection to prevent multiple connections
  - Secure storage of PayPal credentials and access tokens
  - Sandbox and production mode support
  - New endpoints:
    - `GET /dashboard/billing/add-method/paypal/oauth` - Initiates OAuth flow
    - `GET /dashboard/billing/add-method/paypal/callback` - Handles OAuth callback
  - New template: `templates/dashboard/paypal_connect.html` for error handling

- **Comprehensive Payment Documentation**
  - `PAYPAL_SETUP.md` - Detailed PayPal configuration guide with step-by-step instructions
  - `PAYMENT_INTEGRATION_SUMMARY.md` - Complete technical overview with API endpoints and database schema
  - `DEPLOYMENT_CHECKLIST.md` - Production deployment guide with testing procedures
  - `QUICK_START_PAYMENT.md` - Quick reference guide for 5-minute setup

### Fixed
- **Stripe Credit Card Integration**
  - Fixed non-functional "Add Credit Card" button
  - Replaced inline form with professional modal dialog interface
  - Implemented proper Stripe Elements initialization (prevents multiple instances)
  - Added real-time card validation with inline error display
  - Implemented loading states during payment processing
  - Added modal close functionality (× button, Cancel button, click outside)
  - Custom styling to match AISBF dark theme
  - Improved error handling with user-friendly messages

### Changed
- **Enhanced Payment Method Display**
  - Updated `get_user_payment_methods()` in `aisbf/database.py`
  - Added display field logic for different payment types:
    - PayPal: Extracts email from metadata
    - Stripe: Extracts last 4 digits from identifier
    - Cryptocurrency: Extracts wallet address
  - Improved payment method cards in billing page
  - Better icon display for each payment type

- **Updated Dependencies**
  - Added `paypalrestsdk` to `requirements.txt` for PayPal REST API integration

- **Version Updates**
  - Updated version to 0.99.26 in:
    - `setup.py`
    - `pyproject.toml`
    - `aisbf/__init__.py`

### Security
- **Payment Integration Security Features**
  - CSRF protection with state tokens for OAuth flows
  - Session validation on all payment endpoints
  - Secure token storage in database
  - Duplicate payment method detection
  - Input validation on all payment forms
  - HTTPS requirement for production PayPal OAuth

### Templates Modified
- `templates/dashboard/add_payment_method.html` - Stripe modal UI implementation
- `templates/dashboard/billing.html` - Enhanced payment method display
- `templates/dashboard/user_index.html` - Added subscription section
- `templates/dashboard/subscription.html` - Updated styling
- `templates/dashboard/pricing.html` - Updated styling

### Templates Added
- `templates/dashboard/paypal_connect.html` - PayPal error/configuration page

### Documentation
- All 32 templates verified and included in `setup.py`
- PyPI configuration files updated and ready for distribution
- Comprehensive payment integration documentation created

## [0.99.25] - Previous Release

### Added
- ✅ **OAuth2 Authentication Support**
  - Google OAuth2 authentication and signup
  - GitHub OAuth2 authentication and signup
  - Admin configurable OAuth2 providers in dashboard settings
  - Dynamic OAuth2 button display on login and signup pages
  - Automatic user account creation for first time OAuth users
  - Automatic email verification for OAuth authenticated users
  - Full session integration matching existing authentication system
  - PKCE security implemented for Google OAuth2 flow
  - State parameter validation for CSRF protection
  - Proxy-aware redirect URI handling
  - Secure random password generation for OAuth users

## [0.99.20] - 2026-04-11

### Added
- **User Signup Functionality**: Complete user registration system with email verification
  - Admin-controlled signup enable/disable toggle via dashboard settings
  - SMTP server configuration interface in settings page
  - Secure password hashing with SHA256
  - Email verification with time-limited secure tokens
  - Signup form with email and password fields
  - Conditional signup link on login page when enabled
  - Email verification landing page with status messages
  - User accounts are disabled until email is verified

- **SMTP Email System**: Full SMTP email sending capabilities
  - Supports plain, TLS, and SSL SMTP connections
  - Configurable SMTP host, port, username, password, and sender address
  - Proxy-aware verification link generation
  - Verification email templates with proper formatting
  - Connection timeout and error handling

- **User Management System**:
  - Admin user management interface at /dashboard/users
  - Create, edit, delete, and toggle user status
  - Role-based access control (admin / regular user)
  - Users have isolated private configurations
  - Each user gets their own providers, rotations, autoselects
  - User-specific API endpoints and authentication tokens

### Changed
- **Version Bump**: Updated version to 0.99.20 in setup.py, pyproject.toml, and aisbf/__init__.py
- **Authentication System**: Updated to support both config admin and database users
- **Login System**: Added email verification check before allowing login
- **Dashboard Templates**: Updated login page to show conditional signup link

### Fixed
- **Database Schema**: Added backwards compatible database migration for user tables
- **Session Management**: Added sliding session expiration for authenticated users
- **Proxy Awareness**: All verification links respect reverse proxy configurations

## [0.99.5] - 2026-04-09

### Fixed
- **JavaScript Template Syntax**: Fixed malformed url_for() calls in providers.html template
  - Corrected extra quotes in uploadCodexFile function causing syntax errors
  - Fixed remaining hardcoded /dashboard/claude/auth/complete URL
  - All JavaScript syntax errors resolved for proper dashboard functionality

### Changed
- **Version Bump**: Updated version to 0.99.5 in setup.py, pyproject.toml, and aisbf/__init__.py

## [0.99.4] - 2026-04-09

### Fixed
- **OAuth2 Proxy-Awareness**: Fixed OAuth2 authentication endpoints not respecting reverse proxy subpaths
  - Updated all OAuth2 JavaScript fetch calls to use `{{ url_for(request, "...") }}` instead of hardcoded `/dashboard/` paths
  - Fixed Claude, Kilo, Codex, and Qwen OAuth2 authentication flows for reverse proxy deployments
  - Fixed file upload endpoints, rate limits data endpoint, user management endpoints, and autoselect save endpoint
  - OAuth2 authentication buttons now work correctly behind nginx reverse proxy with `/aisbf/` location

### Changed
- **Version Bump**: Updated version to 0.99.4 in setup.py, pyproject.toml, and aisbf/__init__.py

## [0.99.3] - 2026-04-09

### Fixed
- **Template Download Links**: Fixed malformed Jinja2 template syntax in user_providers.html causing download link issues
  - Corrected URL generation for authentication file download links
  - Fixed extension download link in providers.html template
  - All template syntax errors resolved for proper dashboard rendering

### Changed
- **Version Bump**: Updated version to 0.99.3 in setup.py, pyproject.toml, and aisbf/__init__.py

## [0.99.2] - 2026-04-09

### Fixed
- **Jinja2 Template Syntax**: Fixed malformed template code caused by automated URL replacements
  - Corrected nested `{{ }}` template tags in dashboard templates
  - All JavaScript fetch calls now use proper `url_for` syntax
  - Dashboard templates render correctly without syntax errors

### Changed
- **Version Bump**: Updated version to 0.99.2 in setup.py, pyproject.toml, and aisbf/__init__.py

## [0.99.1] - 2026-04-09

### Fixed
- **Reverse Proxy URL Generation**: Fixed login redirect after authentication not respecting proxy subpaths
  - Modified `url_for` function to return relative URLs when behind reverse proxy (detected via `X-Forwarded-Prefix` header)
  - Updated login form action to use `url_for` for consistency
  - Fixed JavaScript fetch calls in providers and rotations templates to use proxy-aware URLs
  - Login redirects now properly go to `domain/aisbf/dashboard` instead of `domain/dashboard`

### Changed
- **Version Bump**: Updated version to 0.99.1 in setup.py, pyproject.toml

## [0.99.0] - 2026-04-09

### Added
- **Qwen Provider (OAuth2)**: Full support for Qwen (Alibaba Cloud) using OAuth2 Device Authorization Grant with PKCE
  - New `qwen` provider type with OpenAI-compatible DashScope API endpoint
  - OAuth2 authentication via `aisbf/auth/qwen.py` with device code flow and PKCE (S256)
  - Provider handler in `aisbf/providers/qwen.py` using OpenAI SDK
  - Dashboard integration with authentication UI (device code flow)
  - Automatic token refresh with cross-process synchronization
  - File-based locking for multi-process token management
  - Credentials stored in `~/.aisbf/qwen_credentials.json`
  - Optional API key mode (bypass OAuth2)
  - Uses Qwen's OAuth2 endpoints (`https://chat.qwen.ai`)
  - No localhost callback port needed (device code flow)
  - Dashboard endpoints: `/dashboard/qwen/auth/start`, `/dashboard/qwen/auth/poll`, `/dashboard/qwen/auth/status`, `/dashboard/qwen/auth/logout`
  - Available models: qwen-plus, qwen-turbo, qwen-max, coder-model
  - Free tier: 1,000 requests/day, 60 requests/minute
  - Comprehensive documentation in AI.PROMPT, README.md, and DOCUMENTATION.md

### Changed
- **Version Bump**: Updated version to 0.99.0 in setup.py, pyproject.toml, and aisbf/__init__.py

## [0.9.8] - 2026-04-04

### Added
- **User-Based Configuration Routing**: All provider, rotation, and autoselect configurations are now saved and retrieved based on user type
  - Config admin (defined in aisbf.json, `user_id=None`) saves configurations to JSON files (`~/.aisbf/providers.json`, `~/.aisbf/rotations.json`, `~/.aisbf/autoselect.json`)
  - Database users (any user from the database, including admin role users) save configurations to the database via `user_providers`, `user_rotations`, and `user_autoselects` tables
  - Dashboard endpoints (`/dashboard/providers`, `/dashboard/rotations`, `/dashboard/autoselect`) now check user type and route accordingly
  - File upload endpoint (`/dashboard/providers/{provider_name}/upload`) supports both config admin (saves to files) and database users (saves to database with metadata)
  - MCP server tools (`set_provider_config`, `set_rotation_config`, `set_autoselect_config`) now accept `user_id` parameter and route to appropriate storage
  - OAuth2 credential handling already implemented this pattern (Claude, Kilo, Codex providers)
- **Codex Provider (OAuth2)**: Full support for OpenAI Codex using OAuth2 Device Authorization Grant
  - New `codex` provider type with OpenAI-compatible API protocol
  - OAuth2 authentication via `aisbf/auth/codex.py` with device code flow
  - Provider handler in `aisbf/providers/codex.py` extending OpenAI protocol
  - Dashboard integration with authentication UI (device code flow)
  - Token refresh with automatic retry
  - API key exchange from ID token for direct API access
  - Credentials stored in `~/.aisbf/codex_credentials.json`
  - Uses OpenAI's OAuth2 endpoints (`https://auth.openai.com`)
  - No localhost callback port needed (device code flow like Kilo)
  - Dashboard endpoints: `/dashboard/codex/auth/start`, `/dashboard/codex/auth/poll`, `/dashboard/codex/auth/status`, `/dashboard/codex/auth/logout`

### Fixed
- **aisbf.sh Host Configuration**: Fixed `aisbf.sh` always launching with `--host 127.0.0.1` regardless of `aisbf.json` configuration
  - Added `find_config_file()` function that checks config locations in the correct order: `~/.aisbf/aisbf.json`, `/usr/share/aisbf/aisbf.json`, `~/.local/share/aisbf/aisbf.json`, then `$SHARE_DIR/config/aisbf.json`
  - Added `get_host()` function that reads `server.host` from the found config file, defaulting to `127.0.0.1` if config cannot be resolved
  - Fixed `get_port()` to correctly read from `server.port` (was reading top-level `port` which doesn't exist in the config structure)
  - Updated `start_server()` and `start_daemon()` to use `HOST=$(get_host)` and pass `--host $HOST` to uvicorn
  - Startup message now shows `Starting AISBF on $HOST:$PORT...` so users can see which address/port is being used

### Changed
- **Version Bump**: Updated version to 0.9.8 in setup.py and pyproject.toml

## [0.9.7] - 2026-04-03

### Fixed
- **PyPI Package Extension Files**: Fixed missing static/extension files in PyPI package
  - Added static/ directory and all extension files to setup.py data_files
  - Includes aisbf-oauth2-extension.zip and all extension source files
  - Extension download endpoint now works correctly after pip install
  - Fixes "Extension files not found" error when downloading from dashboard

### Changed
- **Version Bump**: Updated version to 0.9.7 in setup.py and pyproject.toml

## [0.9.6] - 2026-04-03

### Fixed
- **aisbf.json Installation Path**: Fixed aisbf.json not being copied to ~/.aisbf/ directory on first run
  - Updated _ensure_config_directory() in aisbf/config.py to include aisbf.json in the list of files to copy
  - Previously only providers.json, rotations.json, and autoselect.json were copied
  - This caused aisbf.json to remain in ~/.local/share/aisbf/ instead of being accessible in ~/.aisbf/
  - Now all configuration files are properly copied to the user's home directory for easy editing

### Changed
- **Version Bump**: Updated version to 0.9.6 in setup.py and pyproject.toml

## [0.9.4] - 2026-04-03

### Added
- **Provider Module Refactoring (Phase 2)**: Split monolithic providers module into individual files for better maintainability
  - Created aisbf/providers/base.py with shared utilities (BaseProviderHandler, AnthropicFormatConverter, AdaptiveRateLimiter)
  - Created individual handler files: google.py, openai.py, anthropic.py, claude.py, kilo.py, ollama.py
  - Moved auth modules to aisbf/auth/ subpackage (claude.py, kilo.py, kiro.py)
  - Created kiro subpackage with handler, converters, models, parsers, utils
  - All existing imports continue to work (backward compatible)
- **Kiro-cli Provider Support**: Full support for Kiro (Amazon Q Developer) CLI authentication
  - Device Authorization Grant flow matching official kiro-cli
  - SQLite database-based credential storage
  - Dashboard integration with authentication UI
- **Claude Code (OAuth2) Enhancements**: Fully working OAuth2 PKCE authentication
  - Automatic token refresh with refresh token rotation
  - Chrome extension for remote server callback interception
  - Proxy-aware extension serving for reverse proxy deployments
  - Support for nginx, caddy, and other reverse proxies
- **Kilocode OAuth2 Support**: OAuth2 Device Authorization Grant for Kilo Code
  - Automatic token refresh
  - Dashboard integration with authentication UI
- **Multi-User Dashboard Templates**: Added missing dashboard templates for user management
  - user_index.html, user_providers.html, user_rotations.html
  - user_autoselects.html, user_tokens.html, rate_limits.html

### Fixed
- **Setup.py Data Files Structure**: Fixed incorrect file path handling in data_files that caused files to be installed flat instead of preserving subdirectory structure
  - Split data_files into separate entries for each subpackage (aisbf/, aisbf/providers/, aisbf/providers/kiro/, aisbf/auth/)
  - Properly preserves module structure during installation
- **Missing Template Files**: Added 6 missing dashboard templates to setup.py data_files
- **Virtual Environment Dependencies**: Removed install_requires from setup.py since pypy creates a virtualenv with its own dependencies
- **aisbf.sh Update Logic**: Removed automatic update_venv calls from start_server() and start_daemon() functions
- **Documentation Duplicates**: Removed duplicate entries for Token Usage Analytics and Claude OAuth2 in documentation

### Changed
- **Version Bump**: Updated version to 0.9.4 in setup.py and pyproject.toml

## [0.9.3] - 2026-04-03
- **Setup.py Data Files Structure**: Fixed incorrect file path handling in data_files that caused files to be installed flat instead of preserving subdirectory structure
  - Split data_files into separate entries for each subpackage (aisbf/, aisbf/providers/, aisbf/providers/kiro/, aisbf/auth/)
  - Properly preserves module structure during installation
- **Missing Template Files**: Added 6 missing dashboard templates to setup.py data_files
  - user_index.html, user_providers.html, user_rotations.html, user_autoselects.html, user_tokens.html, rate_limits.html
- **Virtual Environment Dependencies**: Removed install_requires from setup.py since pypy creates a virtualenv with its own dependencies
- **aisbf.sh Update Logic**: Removed automatic update_venv calls from start_server() and start_daemon() functions
  - Dependencies from requirements.txt now only installed when creating venv for the first time
  - Existing venv remains unchanged unless explicitly upgraded

### Changed
- **Version Bump**: Updated version to 0.9.3 in setup.py and pyproject.toml

### Added
- **User-Specific API Endpoints**: New API endpoints for authenticated users to access their own configurations
  - `GET /api/u/{username}/models` - List user's own models
  - `GET /api/u/{username}/providers` - List user's provider configurations
  - `GET /api/u/{username}/rotations` - List user's rotation configurations
  - `GET /api/u/{username}/autoselects` - List user's autoselect configurations
  - `POST /api/u/{username}/chat/completions` - Chat completions using user's own models
  - `GET /api/u/{username}/{config_type}/models` - List models for specific config type
  - Requires Bearer token or query parameter authentication
  - Admin users get access to global + user configs, regular users get user-only configs
  - Global tokens (in aisbf.json) have full access to all configurations
- **MCP User Configuration**: Enhanced MCP server with user-specific tools for authenticated users
  - User can configure their own models, providers, autoselects, and rotations through MCP
  - Admin users get access to both global and user tools
  - Regular users get access to user-only tools
- **Dashboard API Documentation**: User dashboard now includes comprehensive API endpoint documentation
- **Model Metadata Extraction**: Automatic extraction of pricing and rate limit information from provider responses
  - `rate_multiplier` - Cost multiplier for the model
  - `rate_unit` - Pricing unit (e.g., "per million tokens")
  - `prompt_tokens` - Tokens used in prompt
  - `completion_tokens` - Tokens used in completion
  - Auto-configure rate limits on 429 responses with retry-after headers
- **Enhanced Model Metadata**: Extended model information fields
  - `top_provider` - Primary provider for the model
  - `pricing` - Detailed pricing information (prompt/completion costs)
  - `description` - Model description
  - `supported_parameters` - List of supported API parameters
  - `architecture` - Model architecture details
  - Dashboard "Get Models" button to fetch and display model metadata
- **Analytics Filtering**: Filter analytics by provider, model, rotation, and autoselect
  - Dropdown filters in analytics dashboard
  - Real-time chart updates based on selected filters
  - Export filtered data to JSON/CSV
- **Admin User Management**: Complete user management system in dashboard
  - Create, edit, and delete users
  - Role-based access control (admin/user roles)
  - Password management
  - User token management
  - View user statistics and usage
- **Adaptive Rate Limiting**: Intelligent rate limit management that learns from 429 responses
  - Per-provider adaptive rate limiters with learning capability
  - Exponential backoff with jitter (configurable base and jitter factor)
  - Rate limit headroom (stays 10% below learned limits)
  - Gradual recovery after consecutive successful requests
  - 429 pattern tracking with configurable history window
  - Dashboard page showing current limits, 429 counts, success rates, and recovery progress
  - Per-provider reset functionality and reset-all button
  - Configurable via aisbf.json with learning_rate, headroom_percent, recovery_rate, etc.
  - Integration with BaseProviderHandler.apply_rate_limit() and handle_429_error()

### Changed
- **Documentation Updates**: Updated README.md and DOCUMENTATION.md with comprehensive coverage of new features
  - Enhanced User-Specific API Endpoints documentation
  - Added Adaptive Rate Limiting configuration guide
  - Updated Web Dashboard feature list
  - Added Model Metadata Extraction details
  - Improved Analytics Filtering documentation

## [0.9.1] - 2026-03-XX
- **Token Usage Analytics**: Comprehensive analytics dashboard for tracking token usage, costs, and performance
  - Analytics module (`aisbf/analytics.py`) with token usage tracking, cost estimation, and optimization recommendations
  - Dashboard page with charts for token usage over time (1h, 6h, 24h, 7d)
  - Cost estimation per provider (Anthropic, OpenAI, Google, Kiro, OpenRouter)
  - Model performance comparison with latency and error rate tracking
  - Export functionality (JSON, CSV)
  - Optimization recommendations based on usage patterns
  - Integration with RequestHandler, RotationHandler, and AutoselectHandler
  - Support for rotation_id and autoselect_id tracking
  - Real-time request counts and latency tracking
  - Error rates and types tracking
- **Streaming Response Optimization**: Memory-efficient streaming with provider-specific optimizations
  - Chunk Pooling: Reuses chunk objects to reduce memory allocations
  - Backpressure Handling: Flow control to prevent overwhelming consumers
  - Google Delta Calculation: Only sends new text since last chunk
  - Kiro SSE Parsing: Optimized SSE parser with reduced string allocations
  - OptimizedTextAccumulator: Memory-efficient text accumulation with truncation
  - Configurable optimization settings via StreamingConfig
  - 10-20% memory reduction in streaming operations
- **Smart Request Batching**: Intelligent request batching for improved performance
  - Batches similar requests within configurable time window (default: 100ms)
  - Provider-specific batch configurations
  - Automatic batch size optimization
  - 15-25% latency reduction for similar concurrent requests
  - Configurable via aisbf.json with batch_window, max_batch_size, etc.
- **Enhanced Context Condensation**: 8 condensation methods for intelligent token reduction
  - Hierarchical: Separates context into persistent, middle (summarized), and active sections
  - Conversational: Summarizes old messages using LLM or internal model
  - Semantic: Prunes irrelevant context based on current query
  - Algorithmic: Removes duplicates and similar messages using difflib similarity detection
  - Sliding Window: Keeps recent messages with overlapping context from older parts
  - Importance-Based: Scores messages by importance (role, length, questions, recency)
  - Entity-Aware: Preserves messages mentioning key entities (capitalized words, numbers, emails)
  - Code-Aware: Preserves messages containing code blocks
  - Internal model improvements with warm-up functionality
  - Condensation analytics tracking (effectiveness %, latency)
  - Per-model condensation thresholds
  - Adaptive condensation based on context size
  - Condensation method chaining
  - Condensation bypass for short contexts
- **Response Caching (Semantic Deduplication)**: Intelligent response caching system with multiple backend support
  - Multiple backends: In-memory LRU cache, Redis, SQLite, MySQL
  - SHA256-based cache key generation for request deduplication
  - TTL-based expiration (default: 600 seconds)
  - LRU eviction for memory backend with configurable max size
  - Cache statistics tracking (hits, misses, hit rate, evictions)
  - Dashboard endpoints for cache statistics and clearing
  - Granular cache control at model, provider, rotation, and autoselect levels
  - Hierarchical configuration: Model > Provider > Rotation > Autoselect > Global
  - Automatic cache initialization on startup
  - Skip caching for streaming requests
  - 20-30% cache hit rate in typical usage
- **Provider-Native Caching**: 50-70% cost reduction using provider-specific caching mechanisms
  - Anthropic `cache_control` with `{"type": "ephemeral"}`
  - Google Context Caching API (`cached_contents.create`)
  - OpenAI automatic prefix caching (no code change needed)
  - OpenRouter `cache_control` (wraps Anthropic)
  - DeepSeek automatic caching in 64-token chunks
  - Configurable via `enable_native_caching`, `min_cacheable_tokens`, `cache_ttl`
  - Optional `prompt_cache_key` for OpenAI load balancer routing optimization
- **Claude OAuth2 Provider**: Full OAuth2 PKCE authentication for Claude Code (claude.ai)
  - ClaudeAuth class (`aisbf/claude_auth.py`) implementing OAuth2 PKCE flow
  - ClaudeProviderHandler for Claude API integration
  - Automatic token refresh with refresh token rotation
  - Chrome extension for remote server OAuth2 callback interception
  - Dashboard integration with authentication UI
  - Credentials stored in `~/.aisbf/claude_credentials.json`
  - Support for curl_cffi TLS fingerprinting (optional, for Cloudflare bypass)
  - Compatible with official claude-cli credentials
  - OAuth2 endpoints: `/dashboard/claude/auth/start`, `/dashboard/claude/auth/complete`, `/dashboard/claude/auth/status`
  - Extension endpoints: `/dashboard/extension/download`, `/dashboard/oauth2/callback`
  - Comprehensive documentation in CLAUDE_OAUTH2_SETUP.md and CLAUDE_OAUTH2_DEEP_DIVE.md
  - Proxy-aware OAuth2 extension serving: detects X-Forwarded-For, X-Forwarded-Host, X-Real-IP headers
  - Force interception mechanism: extension activates for localhost when OAuth flow initiated from dashboard
  - Supports reverse proxy deployments (nginx, caddy, etc.) with automatic proxy detection
- **Kiro Provider Integration**: Native support for Kiro (Amazon Q Developer / AWS CodeWhisperer)
  - KiroAuth class (`aisbf/kiro_auth.py`) for AWS credential management
  - Support for multiple authentication methods:
    - Kiro IDE credentials file (`~/.config/Code/User/globalStorage/amazon.q/credentials.json`)
    - kiro-cli SQLite database
    - Direct refresh token with AWS SSO OIDC
  - Kiro converters (`aisbf/kiro_converters.py`, `aisbf/kiro_converters_openai.py`) for request/response transformation
  - Kiro parsers (`aisbf/kiro_parsers.py`) for AWS Event Stream parsing
  - Kiro models (`aisbf/kiro_models.py`) for model definitions
  - Kiro utilities (`aisbf/kiro_utils.py`) for helper functions
  - Dashboard support for kiro-specific configuration fields
  - Credential validation for kiro/kiro-cli providers
  - Streaming support with AWS Event Stream parsing
  - Tool calling support with proper finalization
- **TOR Hidden Service Support**: Full support for exposing AISBF over TOR network
  - TorHiddenService class (`aisbf/tor.py`) for managing TOR connections
  - TorConfig model in config.py for TOR configuration management
  - Support for both ephemeral (temporary) and persistent (fixed onion address) hidden services
  - Dashboard TOR configuration UI with real-time status display
  - "Create Persistent" button to convert ephemeral to persistent service
  - MCP `get_tor_status` tool for monitoring TOR hidden service status (fullconfig access required)
  - Automatic TOR service initialization on startup when enabled
  - Proper cleanup on shutdown to remove ephemeral services
  - All AISBF endpoints (API, dashboard, MCP) accessible over TOR network
  - Configurable via aisbf.json or dashboard settings
- **MCP (Model Context Protocol) Server**: Complete MCP server implementation
  - SSE endpoint: `GET /mcp` - Server-Sent Events for MCP communication
  - HTTP endpoint: `POST /mcp` - Direct HTTP transport for MCP
  - MCP tools for model access, configuration management, and system control
  - User authentication support with role-based tool access
  - Admin users get full access to global and user tools
  - Regular users get access to user-only tools
  - Dashboard MCP settings and documentation
- **Multi-User Database Integration**: Comprehensive multi-user support with persistent storage
  - SQLite/MySQL database backends with automatic table creation and migration
  - User management with role-based access control (admin/user roles)
  - Isolated configurations per user (providers, rotations, autoselects)
  - API token management with usage tracking
  - Token usage tracking and analytics per user
  - Automatic database cleanup with configurable retention periods
  - Dashboard user management interface (admin only)
  - User dashboard for personal configuration and usage statistics
- **Flexible Caching System**: Multi-backend caching for improved performance
  - Redis cache support for high-performance distributed caching
  - SQLite/MySQL cache backends for persistent caching
  - File-based cache for legacy compatibility
  - Memory cache for ephemeral caching
  - Automatic fallback between cache backends
  - Configurable TTL per data type
  - Cache for model embeddings, provider models, and other cached data
- **NSFW/Privacy Content Filtering**: Automatic content classification and model routing
  - Models can be flagged with `nsfw` and `privacy` boolean flags
  - Automatic analysis of last 3 user messages for content classification
  - Routes requests only to appropriate models based on content
  - Returns 404 if no suitable models available
  - Configurable classification windows
  - Global enable/disable via `classify_nsfw` and `classify_privacy` settings
- **Semantic Model Selection**: Fast hybrid BM25 + semantic search for autoselect
  - Uses sentence transformers for content understanding
  - Combines keyword matching with semantic similarity
  - Automatic model library indexing and caching
  - Faster than AI-based selection (no API calls)
  - Lower costs (no tokens consumed)
  - Deterministic results based on content similarity
  - Automatic fallback to AI selection if semantic fails
  - Enable via `classify_semantic: true` in autoselect config
- **OpenRouter-Style Extended Fields**: Enhanced model metadata
  - `description` - Model description
  - `context_length` - Maximum context size
  - `architecture` - Model architecture details
  - `pricing` - Detailed pricing information
  - `top_provider` - Primary provider
  - `supported_parameters` - List of supported API parameters
  - `default_parameters` - Default parameter values
- **Proxy-Awareness**: Full support for reverse proxy deployments
  - ProxyHeadersMiddleware for automatic proxy header detection
  - Supports X-Forwarded-Proto, X-Forwarded-Host, X-Forwarded-Port, X-Forwarded-Prefix, X-Forwarded-For
  - Automatic URL generation based on proxy configuration
  - Template integration with proxy-aware url_for() function
  - Support for subpath deployments
  - Comprehensive nginx configuration examples in DOCUMENTATION.md
- **Configurable Error Cooldown**: Customizable cooldown periods after consecutive failures
  - `error_cooldown` field in Model class for model-specific cooldown
  - `default_error_cooldown` field in ProviderConfig for provider-level defaults
  - `default_error_cooldown` field in RotationConfig for rotation-level defaults
  - Cascading configuration: model > provider > rotation > system default (300 seconds)
  - Replaces hardcoded 5-minute cooldown with flexible configuration
- **SSL/TLS Support**: Built-in HTTPS support with automatic certificate management
  - Self-signed certificate generation for development/testing
  - Let's Encrypt integration with automatic certificate generation and renewal
  - Automatic certificate expiry checking on startup
  - Renewal when certificates expire within 30 days
  - Dashboard SSL/TLS configuration UI
- **Web Dashboard Enhancements**: Comprehensive web-based management interface
  - Provider management with API key configuration
  - Rotation configuration with weighted load balancing
  - Autoselect configuration with AI-powered selection
  - Server settings management (SSL/TLS, authentication, TOR)
  - User management (admin only)
  - Token usage analytics with charts and export
  - Rate limits dashboard with adaptive learning
  - Cache statistics and management
  - Real-time monitoring and status display
  - Collapsible UI sections for better organization
- **CLI Argument Support**: Command-line arguments for server configuration
  - Port configuration via `--port` argument
  - Host binding via `--host` argument
  - Default port changed to 17765
- **Intelligent 429 Rate Limit Handling**: Automatic rate limit detection and configuration
  - Parses retry-after headers from 429 responses
  - Auto-configures rate limits based on provider responses
  - Exponential backoff with jitter
  - Configurable retry strategies

### Fixed
- **Model Class Compatibility**: Model class now supports OpenRouter metadata fields preventing crashes in models list API
- **Field Alignment**: Aligned Model class with ProviderModelConfig, RotationConfig, and AutoselectConfig field definitions
- **Kiro Streaming**: Fixed premature tool call finalization in Kiro streaming responses
- **Kiro Credentials**: Fixed credential validation to handle dict-based config
- **Python 3.13 Compatibility**: Fixed template session references and Jinja2 template caching for Python 3.13
- **Ollama Provider**: Fixed Ollama Provider Handler initialization
- **PyPI Package**: Include mcp.py, tor.py and kiro modules in distribution
- **Google Tool Calling**: Fixed Google provider tool formatting and tool call extraction in streaming responses
- **Streaming Error Responses**: Fixed error response handling in streaming mode
- **Rotation Error Messages**: Improved error messages when no models are available in rotation
- **Assistant Wrapper Pattern**: Handle assistant wrapper pattern in streaming responses
- **Tool Call Parsing**: Robust JSON extraction for tool calls in streaming responses
- **Unicode Handling**: Decode unicode escape sequences in tool JSON
- **Error Message Formatting**: Improved error message formatting with bold text and JSON pretty printing
- **HTTP Status Codes**: Use appropriate status codes (429 vs 503) based on notifyerrors configuration
- **Duplicate Error Messages**: Skip first line of error_details to avoid duplication

### Changed
- **Virtual Environment Handling**: Improved venv handling to use system-installed aisbf package
- **Auto-Update Feature**: Auto-update venv on pip package upgrade
- **Default Port**: Changed default port from 8000 to 17765
- **Build Script**: Automatic --break-system-packages detection in build.sh
- **Configuration Architecture**: Centralized API key storage in providers.json
  - API keys stored only in provider definitions
  - Rotation and autoselect configurations reference providers by name only
  - Provider-only entries in rotations (no models specified) randomly select from provider's models
  - Default settings support at provider and rotation levels
  - Settings priority: model-specific > rotation defaults > provider defaults
- **Error Handling**: Always return formatted error responses for rotation providers with appropriate status codes

## [0.8.0] - 2026-03-XX
### Added
- Smart Request Batching with 15-25% latency reduction
- Provider-specific batch configurations
- Automatic batch size optimization

## [0.7.0] - 2026-03-XX
### Added
- Enhanced Context Condensation with 8 methods
- Condensation analytics tracking
- Internal model improvements with warm-up functionality

## [0.6.0] - 2026-03-XX
### Added
- Response Caching with semantic deduplication
- Multiple cache backends (memory, Redis, SQLite, MySQL)
- Cache statistics and management dashboard

## [0.5.0] - 2026-03-XX
### Added
- TOR Hidden Service support
- Ephemeral and persistent hidden services
- Dashboard TOR configuration UI

## [0.4.0] - 2026-02-XX
### Added
- Configuration refactoring with centralized API key storage
- Autoselect enhancements with improved prompt structure
- Provider-level default settings

## [0.3.3] - 2026-02-XX
### Added
- Improved error messages when no models are available in rotation
- notifyerrors configuration to rotations

## [0.2.7] - 2026-02-07
### Added
- max_request_tokens support for automatic request splitting
- Token counting utilities using tiktoken and langchain-text-splitters
- Automatic request splitting when exceeding token limits

## [0.2.6] - 2026-02-06
### Added
- Comprehensive API endpoint documentation in README.md and DOCUMENTATION.md
- Detailed sections for General, Provider, Rotation, and Autoselect endpoints
- Documentation for rotation load balancing and AI-assisted autoselect

## [0.1.2] - 2026-02-06
### Changed
- System installation path from /usr/local/share/aisbf to /usr/share/aisbf
- aisbf.sh script to dynamically determine correct paths at runtime
- Script checks for /usr/share/aisbf first, then falls back to ~/.local/share/aisbf
- config.py to check for /usr/share/aisbf instead of /usr/local/share/aisbf

### Added
- Comprehensive logging module with rotating file handlers
- Log files stored in /var/log/aisbf (root) or ~/.local/var/log/aisbf (user)
- Automatic log directory creation
- Rotating file handlers with 50MB max file size and 5 backup files
- Separate log files for general logs (aisbf.log) and error logs (aisbf_error.log)
- Console logging for immediate feedback

## [0.1.1] - 2026-02-06
### Changed
- Version bump for PyPI release

## [0.1.0] - 2026-02-06
### Initial Release
- First public release of AISBF
- Complete AI Service Broker Framework
- Support for multiple AI providers (Google, OpenAI, Anthropic, Ollama)
- Provider rotation and error tracking
- Comprehensive configuration management
- Web dashboard for configuration
- Streaming support
- Rate limiting and error handling
- OpenAI-compatible API endpoints
