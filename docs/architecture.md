# Initial Architecture

The repository uses a small monorepo layout. The Next.js TypeScript frontend is separate from the Python FastAPI backend and communicates with it over HTTP. The initial backend route reports service health and does not load media or perform analysis.

Python and frontend dependencies are pinned in their respective manifests. Local configuration is supplied through environment variables and an ignored `.env` file. The architecture leaves room for later worker and storage components without implementing them in this foundation milestone.
