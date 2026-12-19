import * as crypto from "node:crypto";
import * as http from "node:http";
import type * as net from "node:net";

const LOOPBACK_HOSTS = new Set(["127.0.0.1", "localhost", "::1", "[::1]"]);
const MAX_FRAME_BYTES = 16 * 1024 * 1024;

export type WsMessageHandler = (text: string) => void;
export type WsCloseHandler = (code: number, reason: string) => void;

/**
 * Dependency-free RFC-6455 client restricted to loopback HTTP/WS endpoints so the
 * VS Code extension bundles cleanly with zero third-party runtime dependencies.
 */
export class LoopbackWebSocket {
  private socket: net.Socket | null = null;
  private buffer: Buffer = Buffer.alloc(0);
  private closed = false;
  private messageHandlers: WsMessageHandler[] = [];
  private closeHandlers: WsCloseHandler[] = [];
  private fragmentedChunks: Buffer[] = [];
  private fragmentedOpcode = 0;

  onMessage(handler: WsMessageHandler): void {
    this.messageHandlers.push(handler);
  }

  onClose(handler: WsCloseHandler): void {
    this.closeHandlers.push(handler);
  }

  async connect(wsUrl: string, timeoutMs = 8000): Promise<void> {
    const parsed = new URL(wsUrl);
    if (parsed.protocol !== "ws:") {
      throw new Error("Only ws:// loopback connections are supported.");
    }
    if (!LOOPBACK_HOSTS.has(parsed.hostname.toLowerCase())) {
      throw new Error(`Refusing non-loopback WebSocket host: ${parsed.hostname}`);
    }

    const key = crypto.randomBytes(16).toString("base64");
    const port = parsed.port ? Number(parsed.port) : 80;
    const reqPath = `${parsed.pathname}${parsed.search}`;

    await new Promise<void>((resolve, reject) => {
      let settled = false;
      const fail = (err: Error) => {
        if (!settled) {
          settled = true;
          reject(err);
        }
      };

      const req = http.request({
        hostname: parsed.hostname,
        port,
        path: reqPath,
        method: "GET",
        headers: {
          Host: parsed.host,
          Connection: "Upgrade",
          Upgrade: "websocket",
          "Sec-WebSocket-Version": "13",
          "Sec-WebSocket-Key": key,
        },
      });

      const timer = setTimeout(() => {
        req.destroy(new Error("WebSocket handshake timed out."));
      }, timeoutMs);

      req.on("upgrade", (res, socket, head) => {
        clearTimeout(timer);
        const expected = crypto
          .createHash("sha1")
          .update(`${key}258EAFA5-E914-47DA-95CA-C5AB0DC85B11`)
          .digest("base64");
        if (res.headers["sec-websocket-accept"] !== expected) {
          socket.destroy();
          fail(new Error("Invalid WebSocket handshake signature."));
          return;
        }
        this.socket = socket;
        socket.on("data", (chunk: Buffer) => this.handleData(chunk));
        socket.on("error", () => this.finishClose(1006, "socket error"));
        socket.on("close", () => this.finishClose(1000, "closed"));
        if (head && head.length > 0) {
          this.handleData(head);
        }
        settled = true;
        resolve();
      });

      req.on("response", (res) => {
        clearTimeout(timer);
        res.resume();
        fail(new Error(`WebSocket upgrade rejected (${res.statusCode ?? 0}).`));
      });

      req.on("error", (err) => {
        clearTimeout(timer);
        fail(err);
      });

      req.end();
    });
  }

  sendJson(payload: unknown): void {
    this.sendText(JSON.stringify(payload));
  }

  sendText(text: string): void {
    if (this.closed || !this.socket || this.socket.destroyed) return;
    this.writeFrame(0x1, Buffer.from(text, "utf8"));
  }

  close(code = 1000): void {
    if (this.closed) return;
    if (this.socket && !this.socket.destroyed) {
      const body = Buffer.alloc(2);
      body.writeUInt16BE(code, 0);
      this.writeFrame(0x8, body);
      this.socket.end();
    }
    this.finishClose(code, "client close");
  }

  private writeFrame(opcode: number, payload: Buffer): void {
    if (!this.socket || this.socket.destroyed) return;
    const len = payload.length;
    const headerLen = len < 126 ? 2 : len < 65536 ? 4 : 10;
    const frame = Buffer.alloc(headerLen + 4 + len);
    frame[0] = 0x80 | (opcode & 0x0f);
    if (len < 126) {
      frame[1] = 0x80 | len;
    } else if (len < 65536) {
      frame[1] = 0x80 | 126;
      frame.writeUInt16BE(len, 2);
    } else {
      frame[1] = 0x80 | 127;
      frame.writeBigUInt64BE(BigInt(len), 2);
    }
    const maskOffset = headerLen;
    const mask = crypto.randomBytes(4);
    mask.copy(frame, maskOffset);
    for (let i = 0; i < len; i++) {
      frame[maskOffset + 4 + i] = payload[i] ^ mask[i & 3];
    }
    this.socket.write(frame);
  }

  private handleData(chunk: Buffer): void {
    this.buffer = Buffer.concat([this.buffer, chunk]);
    while (this.buffer.length >= 2) {
      const first = this.buffer[0];
      const second = this.buffer[1];
      const fin = (first & 0x80) !== 0;
      const opcode = first & 0x0f;
      const masked = (second & 0x80) !== 0;
      let length = second & 0x7f;
      let offset = 2;

      if (length === 126) {
        if (this.buffer.length < offset + 2) return;
        length = this.buffer.readUInt16BE(offset);
        offset += 2;
      } else if (length === 127) {
        if (this.buffer.length < offset + 8) return;
        const bigLen = this.buffer.readBigUInt64BE(offset);
        if (bigLen > BigInt(MAX_FRAME_BYTES)) {
          this.close(1009);
          return;
        }
        length = Number(bigLen);
        offset += 8;
      }

      if (length > MAX_FRAME_BYTES) {
        this.close(1009);
        return;
      }
      const maskLen = masked ? 4 : 0;
      if (this.buffer.length < offset + maskLen + length) return;

      let payload = this.buffer.subarray(offset + maskLen, offset + maskLen + length);
      if (masked) {
        const mask = this.buffer.subarray(offset, offset + 4);
        const unmasked = Buffer.alloc(length);
        for (let i = 0; i < length; i++) {
          unmasked[i] = payload[i] ^ mask[i & 3];
        }
        payload = unmasked;
      }
      this.buffer = this.buffer.subarray(offset + maskLen + length);

      if (opcode === 0x8) {
        const closeCode = payload.length >= 2 ? payload.readUInt16BE(0) : 1000;
        const reason = payload.length > 2 ? payload.subarray(2).toString("utf8") : "";
        this.finishClose(closeCode, reason);
        return;
      }
      if (opcode === 0x9) {
        this.writeFrame(0xA, payload);
        continue;
      }
      if (opcode === 0xA) {
        continue;
      }

      if (opcode === 0x0) {
        this.fragmentedChunks.push(payload);
      } else {
        this.fragmentedOpcode = opcode;
        this.fragmentedChunks = [payload];
      }

      if (fin && (this.fragmentedOpcode === 0x1 || this.fragmentedOpcode === 0x2)) {
        const complete = Buffer.concat(this.fragmentedChunks);
        this.fragmentedChunks = [];
        if (this.fragmentedOpcode === 0x1) {
          const text = complete.toString("utf8");
          for (const handler of this.messageHandlers) {
            handler(text);
          }
        }
      }
    }
  }

  private finishClose(code: number, reason: string): void {
    if (this.closed) return;
    this.closed = true;
    if (this.socket && !this.socket.destroyed) {
      this.socket.destroy();
    }
    for (const handler of this.closeHandlers) {
      handler(code, reason);
    }
  }
}
