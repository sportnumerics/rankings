import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import test from 'node:test';
import { GetObjectCommand, S3Client } from '@aws-sdk/client-s3';

const load = createRequire(__filename);
// Next supplies React's server cache at runtime; use its server build in Node.
const react = load.resolve('react');
load.cache[react] = { exports: load('next/dist/compiled/react') } as NodeModule;
process.env.DATA_BUCKET = 'rankings-test';
process.env.DATA_BUCKET_PREFIX = 'rankings/data';

const { getYears, getCurrentYear } = load('./years');
const { GET: healthCheck } = load('../api/health/route');

type TestContext = Parameters<NonNullable<Parameters<typeof test>[0]>>[0];

function stubS3(t: TestContext, body: unknown) {
    return t.mock.method(S3Client.prototype, 'send', async (command: GetObjectCommand) => {
        assert.ok(command instanceof GetObjectCommand, 'season discovery must not list S3');
        assert.deepEqual(command.input, { Bucket: 'rankings-test', Key: 'rankings/data/seasons.json' });
        return { Body: { transformToString: async () => JSON.stringify(body) } };
    });
}

test('navigation reads published seasons with one GET and preserves season order', async t => {
    const send = stubS3(t, ['2021', '2026', '2028', '2026']);
    assert.deepEqual(await getYears(), [
        { id: '2028' }, { id: '2026' }, { id: '2021', unavailable: ['mcla1', 'mcla2'] },
    ]);
    assert.equal(send.mock.callCount(), 1);
    assert.equal(await getCurrentYear(), '2028');
});

test('health probes the same manifest and rejects unusable data without listing', async t => {
    const send = stubS3(t, ['2026']);
    assert.equal((await healthCheck()).status, 200);
    send.mock.mockImplementation(async () => ({ Body: { transformToString: async () => '[]' } }));
    assert.equal((await healthCheck()).status, 503);
    assert.equal(send.mock.callCount(), 2);
});

test('a missing manifest does not fall back to S3 listing', async t => {
    const send = t.mock.method(S3Client.prototype, 'send', async (command: GetObjectCommand) => {
        assert.ok(command instanceof GetObjectCommand);
        throw Object.assign(new Error('not found'), { name: 'NoSuchKey' });
    });
    await assert.rejects(getYears());
    assert.equal(send.mock.callCount(), 1);
});
