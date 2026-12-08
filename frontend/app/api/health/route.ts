import { NextResponse } from 'next/server';

export const dynamic = 'force-dynamic';

export async function GET() {
  const health = {
    ok: true,
    timestamp: new Date().toISOString(),
    gitSha: process.env.GIT_SHA || process.env.VERCEL_GIT_COMMIT_SHA || 'unknown',
    buildTime: process.env.BUILD_TIME || 'unknown',
    environment: process.env.NODE_ENV || 'unknown',
  };

  // Probe the same object used by the navigation.
  if (process.env.DATA_BUCKET) {
    try {
      const { getYears } = await import('../../server/years');
      await getYears();

      Object.assign(health, {
        s3: {
          bucket: process.env.DATA_BUCKET,
          accessible: true,
        },
      });
    } catch (error) {
      Object.assign(health, {
        s3: {
          bucket: process.env.DATA_BUCKET,
          accessible: false,
          error: error instanceof Error ? error.message : 'Unknown error',
        },
        ok: false,
      });
    }
  }

  return NextResponse.json(health, {
    status: health.ok ? 200 : 503,
  });
}
