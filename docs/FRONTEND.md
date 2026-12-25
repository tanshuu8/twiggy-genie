# Twiggy Genie frontend

Phase 9 replaces the development landing screen with sign-in and a customer workspace. The app uses React Router with server-backed session restoration before rendering protected pages.

| Route | Experience |
| --- | --- |
| /, /login, /signup | Sign-in and registration |
| /onboarding | Delivery address, dietary preference, allergens, budget, spice and cuisines |
| /chat, /chat/:conversationId | Genie conversation, history, MCP tool activity and approval |
| /explore, /restaurants/:restaurantId | Catalogue search, autocomplete, restaurant filters and menus |
| /orders, /orders/:orderId | Owned order history, simulator timeline, cancellation and eligible last-meal reorder |
| /profile, /addresses, /settings, /settings/mcp | Account preferences, addresses, theme and one-time MCP token setup |

## Design and data

The visual system uses Ember orange, warm neutral surfaces and a dark charcoal theme. Local Manrope and Inter variable fonts are provided by Fontsource. CSS variables control semantic colours, radii, shadows and transition speeds. Glass surfaces are limited to navigation, dialogs and the composer. Dialogs use the native focus boundary, account forms have associated labels, and animations honour reduced-motion settings.

The browser sends credentials on same-site requests and reads its CSRF token from the current authenticated session. Logout clears cached queries and mutations. Only the appearance preference is persisted in browser storage. Orders, profiles, addresses, conversation history and cart data use the existing server APIs.

The chat client reads fetch-based SSE, renders Markdown without raw HTML or remote embedded media, and reuses the original client message UUID when replay is needed. Event IDs are deduplicated within the active turn. Stop streaming closes the browser connection. The server may finish an accepted turn, and reconnecting recovers the original result. MCP trace details show only fields emitted by the backend. Checkout can be confirmed from chat or from the cart sheet. An additional explicit approval is required for totals above ₹2,000.

The browser uses the default saved delivery address for estimates. The cart links directly to the address editor when it needs coordinates. Use the browser location control at the delivery address or enter coordinates manually. The cart and catalogue refresh after an address or preference change. Order tracking polls the existing simulator endpoint. Live voice and live Gemini validation are future work.

Each order covers one restaurant. Adding a dish from a different restaurant prompts the user to keep the cart or switch and add. The server checks the cart version and validates the replacement in one transaction. A stale review or rejected dish preserves the existing items. Chat asks for a fresh quote after a cart change.

## Local and browser verification

Run the development backend at port 8000 after applying Alembic head to the intended PostgreSQL database. Start Vite with npm run dev inside frontend and open http://127.0.0.1:5173. Run npm run lint, npm run typecheck, npm test and npm run build for the frontend checks.

The Chrome walkthrough in frontend/scripts/phase9-browser.mjs uses the isolated frontend at 127.0.0.1:5174 and backend at 127.0.0.1:8001. Configure that backend with a disposable migrated PostgreSQL database and seed the official local catalogue. Set LLM_PROVIDER to disabled, MCP_SERVER_URL to http://127.0.0.1:8001/mcp and allow http://127.0.0.1:5174 as a CORS origin. Start the second Vite server with VITE_API_URL set to http://127.0.0.1:8001. Run the script with TWIGGY_BROWSER_QA set to isolated and TWIGGY_PLAYWRIGHT_MODULE pointing to the installed Playwright index.mjs. The script writes screenshots to .runtime/phase9-screenshots by default.

The local check passed three SSE parser tests and three PostgreSQL/MCP integration tests covering browser CSRF, reconnect and high-value approval. Chrome exercised the actual catalogue, cart, stream, and both checkout paths. It captured sign-in and chat at eight widths from 360px to 1920px. Set TWIGGY_CAPTURE_BREAKPOINTS to 1 to reproduce the per-width captures.

## Photography

The official v1 release contains structured catalogue and intent records without image assets or image URL fields. The WebP files in frontend/public/food are original illustrations generated with the built-in image tool and optimized locally. Dish and cuisine photos are labeled illustrative. Unmapped dishes use the local cloche placeholder. Catalogue data governs dietary labels and recommendations.

| Asset | Generation brief |
| --- | --- |
| indian-table.webp | Portrait editorial Indian spread with paneer tikka masala, blistered naan, chutney and pickled onions on dark stone. Warm directionally lit styling with negative space for the auth heading. |
| pizza.webp | Artisan margherita with blistered crust and basil on warm dark stone. |
| biryani.webp | Saffron Hyderabad biryani with fried onions and herbs in a brass bowl, seen from a three-quarter angle. |
| veg-biryani.webp | Vegetarian biryani with paneer, peas, carrots, saffron and mint in a brass bowl. |
| south-indian.webp | Crisp masala dosa on dark ceramic with coconut chutney and sambar. |
| noodles.webp | Indian Chinese Hakka noodles with vegetables and chilli oil in dark ceramic. |
| chaat.webp | Sprouted mung chaat with pomegranate, lime, tomatoes and coriander. |
| seafood.webp | Kerala-style grilled prawns with lime and curry leaves. |
| street-food.webp | Golden samosas with mint and tamarind chutneys. |
| dessert.webp | Gulab jamun with saffron syrup and pistachios. |
| thali.webp | South Indian vegetarian coastal thali with rice, sambar, poriyal, rasam, curd and papad. |
| butter-chicken.webp | Grilled chicken pieces in a creamy tomato makhani sauce in a dark bowl. |
| chettinad-chicken.webp | Chettinad chicken with pepper masala, curry leaves and dried chiles. |
| pani-puri.webp | Crisp pani puri with chickpea-potato filling and green spiced pani. |

The catalogue prompts used horizontal 3:2 composition, a single centered subject, warm directional light, deep shadows and no branding or text. The login image used a 4:5 portrait composition.

Dish cards use a dish-specific illustration or a neutral placeholder. Name matches use the known subject of the illustration and respect the catalogue's dietary classification. For example, egg and mutton biryani use the placeholder. Cuisine images are used on venue cards with a cuisine illustration label.
