# Zemicon Workspace

Frontend project for the Zemicon Workspace employee management system. The dashboard route includes Admin, Lead, and Employee preview views with static sample data.

## Development

```bash
npm install
npm run dev
```

Open [http://localhost:3000](http://localhost:3000). The root route redirects to `/dashboard`. Use the development preview selector in the top bar to switch roles; it is not authentication or authorization.

## Available scripts

- `npm run dev` — start the development server
- `npm run build` — create a production build
- `npm run start` — start the production server
- `npm run lint` — check the project with ESLint

TypeScript can be checked with `npx tsc --noEmit`.

## Contributor guide

- Keep each role dashboard and its mock data in its own folder under `src/features/dashboard/`.
- Put reusable shell and presentation elements in `src/components/`; keep role-specific content out of shared components.
- Keep navigation labels and role visibility in `src/config/navigation.ts`, and role types in `src/types/roles.ts`.
- Treat the current role selector and all dashboard values as preview-only. Add real workflows only in a separately scoped feature task.
- Before opening a pull request, run `npm run lint`, `npx tsc --noEmit`, and `npm run build`.
