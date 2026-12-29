import YearTeams from "./components/YearTeams";
import { getCurrentYear } from "./server/years";

export const dynamic = 'force-dynamic';
export const revalidate = 600;

export default async function Home({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const [year, resolvedSearchParams] = await Promise.all([getCurrentYear(), searchParams]);
  return <YearTeams params={{ year }} searchParams={resolvedSearchParams} />
}
