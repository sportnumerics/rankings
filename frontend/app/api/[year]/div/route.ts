import { getGame } from "@/app/server/games";
import { dataModeFromSearch } from "@/app/server/parquet";
import { getPlayerStats } from "@/app/server/players";
import { getTeam } from "@/app/server/teams";
import { NextRequest } from "next/server";

function ok(div: string) {
    return Response.json({ div });
}

function bad(message: string, status = 400) {
    return Response.json({ error: message }, { status });
}

export async function GET(request: NextRequest, { params }: { params: Promise<{ year: string }> }) {
    const { year } = await params;
    const team = request.nextUrl.searchParams.get('team');
    const player = request.nextUrl.searchParams.get('player');
    const game = request.nextUrl.searchParams.get('game');
    const mode = dataModeFromSearch({ dataMode: request.nextUrl.searchParams.get('dataMode') ?? undefined });

    try {
        if (team) {
            const { body: schedule } = await getTeam({ year, team, mode });
            if (!schedule.team?.div) {
                return bad('team division unavailable', 404);
            }
            return ok(schedule.team.div);
        } else if (player) {
            const { body: stats } = await getPlayerStats({ year, player, mode: 'json' });
            const div = stats.team?.div;
            if (div) {
                return ok(div);
            }

            const teamId = stats.team?.id;
            if (!teamId) {
                return bad('player team unavailable', 404);
            }

            const { body: schedule } = await getTeam({ year, team: teamId, mode });
            if (!schedule.team?.div) {
                return bad('player division unavailable', 404);
            }
            return ok(schedule.team.div);
        } else if (game) {
            const { body } = await getGame({ year, game, mode });
            const div = body.home_team?.div ?? body.away_team?.div;
            if (!div) {
                return bad('game division unavailable', 404);
            }
            return ok(div);
        }

        return bad('Must supply either a `team`, `player`, or `game` search parameter.');
    } catch (error) {
        console.error('division lookup failed', { year, team, player, game, mode, error });
        return bad('division lookup failed', 500);
    }
}
