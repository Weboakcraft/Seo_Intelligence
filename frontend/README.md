# Frontend (React + Vite + Chart.js)

```bash
npm install
npm run dev        # http://localhost:5173 — set API_BASE in public/config.js
npm run build      # → dist/ (deployed to GitHub Pages by .github/workflows/pages.yml)
```

`public/config.js` holds only the backend URL — never put secrets in the frontend. The app uses hash routing, so it
works on GitHub Pages project sites without server rewrites. Theme (dark/light) is remembered per browser.
