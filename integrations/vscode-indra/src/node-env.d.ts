declare const process: {
  readonly platform: string;
  readonly env: Record<string, string | undefined>;
};

declare function setTimeout(callback: (...args: unknown[]) => void, ms?: number): number;
declare function clearTimeout(id: number): void;
declare function setInterval(callback: (...args: unknown[]) => void, ms?: number): number;
declare function clearInterval(id: number): void;

declare class URL {
  readonly protocol: string;
  readonly hostname: string;
  readonly host: string;
  readonly port: string;
  readonly pathname: string;
  readonly search: string;
  constructor(url: string, base?: string);
}

interface Buffer extends Uint8Array {
  length: number;
  toString(encoding?: string): string;
  copy(target: Buffer, targetStart?: number): number;
  subarray(start?: number, end?: number): Buffer;
  writeUInt16BE(value: number, offset: number): number;
  readUInt16BE(offset: number): number;
  writeBigUInt64BE(value: bigint, offset: number): number;
  readBigUInt64BE(offset: number): bigint;
}

declare const Buffer: {
  alloc(size: number): Buffer;
  from(data: string, encoding?: string): Buffer;
  concat(list: readonly Buffer[]): Buffer;
  byteLength(text: string, encoding?: string): number;
};

declare module "node:os" {
  export function homedir(): string;
}

declare module "node:fs" {
  export function existsSync(path: string): boolean;
  export function readFileSync(path: string, encoding: "utf8"): string;
}

declare module "node:path" {
  export function join(...paths: string[]): string;
  export function resolve(...paths: string[]): string;
  export function basename(p: string): string;
}

declare module "node:crypto" {
  export function randomBytes(size: number): Buffer;
  export function createHash(algorithm: "sha1"): {
    update(data: string): { digest(encoding: "base64"): string };
  };
}

declare module "node:net" {
  export interface Socket {
    readonly destroyed: boolean;
    on(event: "data", listener: (chunk: Buffer) => void): this;
    on(event: "error", listener: (err: Error) => void): this;
    on(event: "close", listener: () => void): this;
    write(data: Buffer): boolean;
    end(): void;
    destroy(): void;
  }
}

declare module "node:http" {
  import type * as net from "node:net";

  export interface IncomingMessage {
    readonly statusCode?: number;
    readonly headers: Record<string, string | string[] | undefined>;
    on(event: "data", listener: (chunk: Buffer) => void): this;
    on(event: "end", listener: () => void): this;
    resume(): void;
  }

  export interface ClientRequest {
    on(event: "upgrade", listener: (res: IncomingMessage, socket: net.Socket, head: Buffer) => void): this;
    on(event: "response", listener: (res: IncomingMessage) => void): this;
    on(event: "error", listener: (err: Error) => void): this;
    on(event: "close", listener: () => void): this;
    write(data: string): void;
    end(): void;
    destroy(error?: Error): void;
  }

  export function request(
    options: {
      hostname: string;
      port: number;
      path: string;
      method: string;
      headers?: Record<string, string>;
    },
    callback?: (res: IncomingMessage) => void,
  ): ClientRequest;
}
