import express, { type Express, type NextFunction, type Request, type Response } from 'express';
import cookieParser from 'cookie-parser';
import multer from 'multer';
import fs from 'node:fs';
import path from 'node:path';
import { ZodError } from 'zod';
import { HttpError, errorBody } from './http';
import { resolveUploadDir } from './db';
import authRoutes from './routes/auth';
import catalogRoutes from './routes/catalog';
import tradeRoutes from './routes/trade';
import adminRoutes from './routes/admin';

export function createApp(): Express {
  const app = express();
  app.disable('x-powered-by');
  app.use((req, res, next) => {
    res.setHeader('X-Content-Type-Options', 'nosniff');
    res.setHeader('Referrer-Policy', 'strict-origin-when-cross-origin');
    res.setHeader('X-Frame-Options', 'SAMEORIGIN');
    next();
  });
  app.use(express.json({ limit: '2mb' }));
  app.use(express.urlencoded({ extended: true, limit: '2mb' }));
  app.use(cookieParser());

  if (process.env.NODE_ENV !== 'test') {
    app.use((req, res, next) => {
      const start = Date.now();
      res.on('finish', () => {
        if (req.path.startsWith('/api') && req.path !== '/api/health') {
          const ms = Date.now() - start;
          console.log(`[api] ${req.method} ${req.originalUrl} -> ${res.statusCode} (${ms}ms)`);
        }
      });
      next();
    });
  }

  app.use('/api', (_req, res, next) => {
    res.setHeader('Cache-Control', 'no-store');
    next();
  });

  app.get('/api/health', (_req, res) => {
    res.json({ ok: true, name: '拾集 RUC API', time: new Date().toISOString() });
  });

  // Uploaded product photos. Seeded editorial images live in /public/images and
  // are served by Vite in dev or the built dist in production.
  app.use('/uploads', express.static(resolveUploadDir(), { fallthrough: true, maxAge: '7d' }));

  app.use('/api', authRoutes);
  app.use('/api', catalogRoutes);
  app.use('/api', tradeRoutes);
  app.use('/api', adminRoutes);

  app.use('/api', (_req, res) => {
    res.status(404).json(errorBody('接口不存在', 'NOT_FOUND'));
  });

  const distDir = path.resolve(process.cwd(), 'dist');
  const indexFile = path.join(distDir, 'index.html');
  if (fs.existsSync(indexFile)) {
    app.use(express.static(distDir, { maxAge: '1h', index: false }));
    app.use((req, res, next) => {
      if (req.method === 'GET' && !req.path.startsWith('/api') && !req.path.startsWith('/uploads')) {
        res.sendFile(indexFile);
        return;
      }
      next();
    });
  } else {
    app.get('/', (_req, res) => {
      res
        .status(200)
        .type('text/plain; charset=utf-8')
        .send('拾集 RUC API 正在运行。请访问 Vite 开发地址 http://127.0.0.1:5173 ，或先执行 npm run build 后重新启动。');
    });
  }

  // Central error handler: always JSON for API calls.
  app.use((err: any, req: Request, res: Response, _next: NextFunction) => {
    if (res.headersSent) return;
    if (err instanceof HttpError) {
      res.status(err.status).json(errorBody(err.message, err.code, err.details));
      return;
    }
    if (err instanceof ZodError) {
      const first = err.issues?.[0];
      const msg = first ? `${first.path.join('.') || '参数'}：${first.message}` : '请求参数不合法';
      res.status(400).json(errorBody(msg, 'VALIDATION_ERROR', err.issues));
      return;
    }
    if (err instanceof multer.MulterError) {
      const msg = err.code === 'LIMIT_FILE_SIZE' ? '图片超过大小限制' : `上传失败：${err.message}`;
      res.status(400).json(errorBody(msg, 'UPLOAD_ERROR'));
      return;
    }
    if (err?.type === 'entity.parse.failed' || err instanceof SyntaxError) {
      res.status(400).json(errorBody('请求体不是合法的 JSON', 'BAD_JSON'));
      return;
    }
    if (err?.status === 413) {
      res.status(413).json(errorBody('请求内容过大', 'PAYLOAD_TOO_LARGE'));
      return;
    }
    console.error('[api] unhandled error', err);
    if (req.path.startsWith('/api')) {
      res.status(500).json(errorBody('服务器开小差了，请稍后重试', 'INTERNAL_ERROR'));
    } else {
      res.status(500).type('text/plain; charset=utf-8').send('服务器内部错误');
    }
  });

  return app;
}
