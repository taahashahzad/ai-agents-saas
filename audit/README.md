# Agentify frontend audit

## Evidence

Playwright with Chrome against local Vite. [Contact sheet](overview.png) shows cropped views. Full screenshots follow. [Source inventory](inventory.md) records pattern matches across 120 files. Counts include conditional styles and are not issue counts.

| Screen | Desktop | Tablet | Phone |
|---|---|---|---|
| Home | [1440](before/home-1440.png) | [768](before/home-768.png) | [390](before/home-390.png) |
| Sign in | [1440](before/login-1440.png) | [768](before/login-768.png) | [390](before/login-390.png) |
| Registration | [1440](before/register-1440.png) | [768](before/register-768.png) | [390](before/register-390.png) |
| Unknown URL | [1440](before/missing-1440.png) | [768](before/missing-768.png) | [390](before/missing-390.png) |
| Standalone chat | [1440](before/widget.html-1440.png) | [768](before/widget.html-768.png) | [390](before/widget.html-390.png) |

The public pages fit the viewport widths tested. The standalone chat is the genuine missing-host state. [Agents](before/agents-1440.png) and [admin](before/admin-1440.png) redirected to login. Protected screens below were assessed from source only. No simulated account, data, or API responses. One console 404 on initial load remains unattributed. External resource failures in the sandbox disappeared on the network-enabled run.

## Public screens

- LandingPage and landing.css — the headline could describe almost any chatbot. Lead with what teams actually do, e.g. “Answer customer questions and book appointments on your website and WhatsApp.”
- The restaurant booking example is the strongest proof. Keep its example label and interactions. Drop the gradient blob and floating labels. Give the confirmed booking the visual emphasis.
- Repeated sparkle labels, colored headline fragments, pills, shadows and radial washes compete with the example. Keep the existing mark, industry imagery and section order. Use plain section headings and one principal action per section.
- At tablet width the demo drops below the copy while the three setup steps stay compressed in a row. Change the layout based on available text width. On phones keep the example choices easy to tap without reducing the type.
- AuthLayout, Sidebar and index.html say Agent Platform or AI Agent Platform. Marketing and AdminLayout say Agentify. Carry the existing Agentify mark through sign-in and use a task heading in place of “Welcome back”.
- Login and registration have visible labels. Input.jsx sets aria-invalid but doesn't automatically associate its error paragraph with the input. Link hints and errors, increase placeholder contrast and retain the existing validation.
- NotFoundPage promises a dashboard to signed-out visitors even though / opens marketing. Label the link according to the destination.
- PublicWidgetPage uses text symbols for the fallback avatar, restart and close. Standalone chat offers retry when a host page is required. Explain this recovery separately from temporary connection failures. Preserve customer branding, voice, streaming and session behavior.

## Workspace and administration · source review

- DashboardLayout uses a fixed viewport with nested scrolling and a 1152px content cap. Test mobile keyboards and short screens. Give data-heavy pages more width while keeping forms narrow.
- Sidebar moves closed links offscreen with a transform. They can remain in keyboard order. Make the closed mobile drawer inert and restore focus on dismissal.
- Modal handles Escape and save locks but lacks built-in focus containment and restoration. Its single-line title can truncate beside header actions. Allow wrapping and preserve the locking rules.
- Dashboard, create business, business details and profile share cards but mix stat tiles, field captions and uppercase metadata. Establish a clear business context and group editable fields separately from account facts.
- Agents and knowledge use custom tab controls, configuration dialogs and playgrounds. Align tab selection, keyboard behavior, response space and loading feedback. Keep document actions and testing reachable at narrow widths.
- Website deployments combine a selector, long settings form and code snippet. Keep the selected deployment apparent, constrain code scrolling and retain localhost help. WhatsApp connection status and recovery should follow the same conventions.
- Business operations and agent requests delegate their main views to feature components. Keep business scope visible when changing filters and distinguish access restrictions from empty results.
- Team uses horizontally scrolling tables. Keep identity and actions visible on phones. Invitations and profile should share role and status conventions, with text alongside color.
- AdminLayout and admin.css introduce a separate dark navigation system. Keep the admin scope explicit while sharing type, control geometry and focus states with the workspace.
- Admin overview, usage, RAG and performance use shared metrics, rankings and trends. Preserve tabular figures, reduce 750-weight numbers and distinguish missing telemetry from zero.
- Admin businesses, agents, requests, their detail pages and errors use dense tables and identifiers. Keep filter scope and row actions visible, allow long IDs to wrap, and check pagination at narrow widths. Settings needs clear validation and save feedback around thresholds.

## Proposed implementation

Use React and Tailwind with shared CSS variables for marketing, workspace, admin and widget defaults. Start with graphite #17252B, paper #F7F9F9 and deep teal #006B63. Use system sans, 14–16px working text, tabular numbers, a 4px spacing scale, 8px controls and 12px panels. Use the existing SVG approach with consistent line weights. Limit transitions to purposeful feedback and respect reduced motion.

Use a short connecting line between a customer request and its recorded outcome wherever that relationship exists. Never imply a completed action without evidence. Keep admin charts and the booking example as the main color moments. No generated imagery or paid service needed.

After approval, verify at the three baseline widths and smaller phone widths. Check keyboard focus, validation, menus, dialogs, reduced motion, scroll containment, console output and build plus Node tests. Signed-in workflows and embedded chat require real authorized access for end-to-end verification. No deployment.
