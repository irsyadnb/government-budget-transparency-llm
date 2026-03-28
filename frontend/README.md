# Frontend — APBD Explorer UI

Next.js 16 frontend for the APBD Explorer. Provides a minimal chat-style interface where users type a natural-language question about Indonesian regional government budgets and see an interactive Vega-Lite chart with a generated narrative.

## Features

- Single-input query bar — free-text prompt in Indonesian
- Animated layout transition after submission
- Interactive Vega / Vega-Lite chart rendered via `vega-embed`
- Narrative text and bullet-point insights returned from the backend
- Dark mode support via Tailwind CSS

## Directory Structure

```
frontend/
├── app/
│   ├── page.tsx          # Root page (server component, renders MainPage)
│   ├── main-page.tsx     # Client-side page: state, submit handler, layout
│   ├── layout.tsx        # Root HTML layout + metadata
│   └── globals.css       # Global styles
├── components/
│   ├── input-bar.tsx     # Prompt input field
│   ├── title.tsx         # App title / branding
│   └── visualization.tsx # Vega-embed wrapper with loading / error states
├── actions/
│   └── query.ts          # fetch wrapper for POST /api/vega-spec
├── lib/
│   └── utils.tsx         # Tailwind class merge utility
└── types/
    └── global.d.ts       # Shared TypeScript types
```

## Setup

### Prerequisites

- Node.js 20+
- Backend running at the URL set in `NEXT_PUBLIC_API_BASE_URL`

### Install

```bash
cd frontend
npm install
```

### Environment

Create a `.env.local` file:

```env
NEXT_PUBLIC_API_BASE_URL=http://localhost:8000
```

### Run

```bash
npm run dev      # development server on http://localhost:3000
npm run build    # production build
npm start        # serve production build
```

## Tech Stack

| Package | Purpose |
|---|---|
| Next.js 16 | React framework (App Router) |
| React 19 | UI |
| Tailwind CSS 4 | Styling |
| Framer Motion | Animated layout transitions |
| vega / vega-lite / vega-embed | Chart rendering |
