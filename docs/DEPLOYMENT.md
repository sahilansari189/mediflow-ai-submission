# Deploy MediFlow on Render and Vercel

## Render API and PostgreSQL

1. Push the repository to a private GitHub repository. In Render, select **New → Blueprint**, connect that repository, and choose its main branch. The root `render.yaml` configures the Docker API and a PostgreSQL database accessible through Render's private network.
2. Enter your administrator email and a unique password of at least 12 characters in Render's secret fields. Render generates the JWT signing secret. Use a fresh database for this deployment. The bootstrap process loads synthetic data and creates a single administrator. It does not copy the local demo accounts.
3. Wait for the API to finish the initial forecast run. Open `/healthz` on its Render URL and confirm that it returns `{"status":"ok"}`. After the service starts successfully, remove `BOOTSTRAP_ADMIN_PASSWORD` from Render. The password hash remains in PostgreSQL.
4. The Blueprint uses free plans. Render's free web service can spin down when idle and the free PostgreSQL instance expires after 30 days. For ongoing use, select a paid database. If the free web instance runs out of memory or exceeds startup time during first-run training, increase API compute before restarting. [Render free-tier limits](https://render.com/docs/free)

## Vercel frontend

1. Import the same GitHub repository in Vercel. Choose `frontend` as the Root Directory and select the Next.js preset. [Vercel monorepo setup](https://vercel.com/docs/monorepos)
2. Set `MEDIFLOW_API_ORIGIN` for Production to the Render HTTPS service origin, such as `https://your-service.onrender.com`. Enter the origin without an API path. The Next.js build configures a same-origin API rewrite and hides the local demo sign-in button.
3. Deploy and open the Vercel URL. Sign in with the administrator account created on Render. Confirm the dashboard shows 25 facilities and 100 medicine SKUs. In Predictive Intelligence, select Aarogyam Central Hospital and Paracetamol 500 mg and confirm the initial forecast is visible.
