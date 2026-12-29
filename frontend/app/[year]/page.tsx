import YearTeams from "../components/YearTeams";

export default async function Page({ params, searchParams }: {
    params: Promise<{ year: string }>,
    searchParams: Promise<Record<string, string | string[] | undefined>>,
}) {
    const [resolvedParams, resolvedSearchParams] = await Promise.all([params, searchParams]);
    return <YearTeams params={resolvedParams} searchParams={resolvedSearchParams} />;
}
