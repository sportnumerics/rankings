import { cache } from 'react';
import 'server-only';
import { GetObjectCommand, S3Client } from "@aws-sdk/client-s3";
import { promises } from "fs";
import { isAbsolute, relative, resolve, sep } from "path";
import Data, { create } from './Data';

interface Source {
    get(key: string): Promise<Data<any>>
}


class S3Source implements Source {
    readonly client = new S3Client({});
    readonly bucket = process.env.DATA_BUCKET;
    readonly prefix = process.env.DATA_BUCKET_PREFIX || 'data';

    async get(key: string) {
        try {
            const response = await this.client.send(new GetObjectCommand({
                Bucket: this.bucket,
                Key: `${this.prefix}/${key}`
            }))
            if (!response.Body) {
                throw new NotFoundError();
            }
            return create(
                JSON.parse(await response.Body?.transformToString()),
                response.LastModified
            );
        } catch (err: any) {
            if (err.name === 'NoSuchKey' || err.$metadata?.httpStatusCode === 404) {
                throw new NotFoundError();
            }
            throw err;
        }
    }
}

function isWithin(root: string, filename: string) {
    const rel = relative(root, filename);
    return !!rel && !isAbsolute(rel) && rel !== '..' && !rel.startsWith('..' + sep);
}

class LocalFileSource implements Source {
    readonly basePath = process.env.DATA_PATH || '';

    async get(key: string) {
        try {
            const root = await promises.realpath(this.basePath);
            const candidate = resolve(root, key);
            if (!isWithin(root, candidate)) throw new NotFoundError();

            // Resolve links as well, so the configured root is the read boundary.
            const filename = await promises.realpath(candidate);
            if (!isWithin(root, filename)) throw new NotFoundError();
            const [stats, file] = await Promise.all([promises.stat(filename), promises.readFile(filename, 'utf8')]);
            return create(
                JSON.parse(file),
                stats.mtime
            );
        } catch (err: any) {
            if (err.code === 'ENOENT') {
                throw new NotFoundError();
            }
            throw err;
        }
    }
}

export class NotFoundError extends Error {

}

function getSource(): Source {
    if (process.env.DATA_BUCKET) {
        return new S3Source();
    } else if (process.env.DATA_PATH) {
        return new LocalFileSource();
    } else {
        throw new Error('No data source provided, set DATA_BUCKET or DATA_PATH environment variables');
    }
}

// Route modules can be imported during a credential-free production build.
// Resolve the configured source on the first actual data read instead.
let origin: Source | undefined;
const source: Source = {
    get: cache(async (key: string) => (origin ??= getSource()).get(key)),
};

export default source;