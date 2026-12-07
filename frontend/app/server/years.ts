import 'server-only';
import { Year } from "./types";
import source from './source';

export async function getYears(): Promise<Year[]> {
    const { body }: { body: unknown } = await source.get('seasons.json');
    if (!Array.isArray(body) || body.length === 0 ||
        !body.every(id => typeof id === 'string' && /^[0-9]{4}$/.test(id) && id >= '2021')) {
        throw new Error('Invalid seasons.json manifest');
    }
    return Array.from(new Set<string>(body)).sort().reverse().map(id =>
        id === '2021' ? { id, unavailable: ['mcla1', 'mcla2'] } : { id });
}

export async function getCurrentYear(): Promise<string> {
  const years = await getYears();
  return latestYear(years);
}

export function latestYear(years: Year[]) {
  years.sort((a, b) => Number(b.id) - Number(a.id));
  return years[0].id;
}
