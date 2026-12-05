# Migrations do Supabase

1. Instale a CLI do Supabase.
2. Vincule o projeto: `supabase link --project-ref <project-ref>`.
3. Aplique: `supabase db push`.
4. Configure no `.env`:
   - `BETTY_SUPABASE_URL=https://<project-ref>.supabase.co`
   - `BETTY_SUPABASE_ANON_KEY=<chave publishable ou anon>`

Não use `service_role` no cliente da Betty. Todas as tabelas privadas possuem RLS por `auth.uid()`.
