import { useCallback, useRef, useState, type FormEvent } from 'react';
import { Link, Navigate, useNavigate, useSearchParams } from 'react-router-dom';
import {
  ArrowRight,
  Eye,
  EyeOff,
  Info,
  LoaderCircle,
  Lock,
  Package,
  ShieldCheck,
  Sparkles,
  User,
} from 'lucide-react';
import { toast } from 'sonner';
import { DEMO_ACCOUNTS, POINT_RULES } from '@shared/constants';
import type { Role } from '@shared/types';
import { AuthFrame } from '@/components/account/AuthFrame';
import { REMEMBER_LOGIN_KEY, greetingForNow, safeRedirect } from '@/components/account/utils';
import { Alert, Button, Field, Input } from '@/components/ui';
import { errorMessage } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { cn } from '@/lib/cn';
import { formatPoints } from '@/lib/format';

type DemoAccount = (typeof DEMO_ACCOUNTS)[number];

const DEMO_ICONS = [User, Package, ShieldCheck];
const DEMO_TONES = ['bg-sky-soft text-sky', 'bg-sage-soft text-sage', 'bg-crimson-50 text-crimson-700'];

interface LoginFieldErrors {
  loginId?: string;
  password?: string;
}

function readRememberedLoginId(): string {
  try {
    return window.localStorage.getItem(REMEMBER_LOGIN_KEY) ?? '';
  } catch {
    return '';
  }
}

export default function LoginPage() {
  const [searchParams] = useSearchParams();
  const redirect = safeRedirect(searchParams.get('redirect'));
  const navigate = useNavigate();
  const { user, loading, login } = useAuth();

  const [loginId, setLoginId] = useState(readRememberedLoginId);
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [remember, setRemember] = useState(() => readRememberedLoginId() !== '');
  const [fieldErrors, setFieldErrors] = useState<LoginFieldErrors>({});
  const [error, setError] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [demoPending, setDemoPending] = useState<string | null>(null);
  const [demoTouched, setDemoTouched] = useState(false);

  const loginIdRef = useRef<HTMLInputElement>(null);
  const passwordRef = useRef<HTMLInputElement>(null);

  const destination = useCallback(
    (role: Role) => redirect ?? (role === 'admin' ? '/admin' : '/'),
    [redirect],
  );
  const registerTo = redirect ? `/register?redirect=${encodeURIComponent(redirect)}` : '/register';

  const clearErrors = useCallback(() => {
    if (error) setError('');
    if (fieldErrors.loginId || fieldErrors.password) setFieldErrors({});
    setDemoTouched(false);
  }, [error, fieldErrors.loginId, fieldErrors.password]);

  /**
   * `rememberChoice === undefined` leaves any remembered login id untouched (used by demo login).
   */
  async function performLogin(rawId: string, pwd: string, rememberChoice?: boolean) {
    const id = rawId.trim();
    const loggedIn = await login(id, pwd);
    try {
      if (rememberChoice === true) window.localStorage.setItem(REMEMBER_LOGIN_KEY, id);
      else if (rememberChoice === false) window.localStorage.removeItem(REMEMBER_LOGIN_KEY);
    } catch {
      // Remembering the id is a convenience only; ignore private-mode storage errors.
    }
    toast.success(
      loggedIn.role === 'admin' ? `欢迎回来，${loggedIn.nickname}。正在进入管理后台` : `欢迎回来，${loggedIn.nickname}。`,
    );
    navigate(destination(loggedIn.role), { replace: true });
  }

  function fillDemo(account: DemoAccount) {
    if (submitting) return;
    setLoginId(account.loginId);
    setPassword(account.password);
    setFieldErrors({});
    setError('');
    setDemoPending(null);
    setDemoTouched(true);
  }

  async function handleDemo(account: DemoAccount) {
    if (submitting) return;
    fillDemo(account);
    setSubmitting(true);
    setDemoPending(account.loginId);
    setError('');
    setFieldErrors({});
    try {
      await performLogin(account.loginId, account.password);
    } catch (err) {
      const message = errorMessage(err);
      setError(message);
      toast.error(message);
    } finally {
      setSubmitting(false);
      setDemoPending(null);
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting) return;
    const next: LoginFieldErrors = {};
    if (!loginId.trim()) next.loginId = '请输入学号或管理员账号';
    if (!password) next.password = '请输入密码';
    else if (password.length < 6) next.password = '密码至少 6 位，请检查后重试';
    setFieldErrors(next);
    if (next.loginId || next.password) {
      setError('');
      requestAnimationFrame(() => {
        (next.loginId ? loginIdRef : passwordRef).current?.focus();
      });
      return;
    }
    setError('');
    setSubmitting(true);
    setDemoPending(null);
    try {
      await performLogin(loginId, password, remember);
    } catch (err) {
      const message = errorMessage(err);
      setError(message);
      toast.error(message);
    } finally {
      setSubmitting(false);
    }
  }

  // Already signed in (or session restored): skip the form and honour a safe redirect.
  if (!loading && user && !submitting) {
    return <Navigate to={destination(user.role)} replace />;
  }

  return (
    <AuthFrame switchText="还没有账号？" switchLabel="立即注册" switchTo={registerTo}>
      <div className="animate-rise">
        <p className="eyebrow no-rule text-[10.5px]">WELCOME BACK · {greetingForNow()}</p>
        <h1 className="mt-3 font-serif text-[30px] font-bold leading-[1.28] tracking-tight text-ink sm:text-[36px]">
          回到拾集，
          <br className="sm:hidden" />
          继续你的流转。
        </h1>
        <p className="mt-3 text-[13px] leading-[1.85] text-ink-soft/80">
          用学号登录，看看收藏的好物、待处理的订单，或把闲置交给下一位同学。
        </p>
      </div>

      {error ? (
        <div role="alert" className="animate-fade-in mt-5">
          <Alert tone="error">
            <p className="font-semibold">登录没有成功</p>
            <p className="mt-0.5">{error}</p>
            <p className="mt-1 text-[12px] text-crimson-700/80">不确定密码？可以点击下方演示账号，一键体验。</p>
          </Alert>
        </div>
      ) : null}

      <form onSubmit={handleSubmit} noValidate className="mt-5 space-y-4">
        <Field
          label="学号 / 管理员账号"
          htmlFor="loginId"
          error={fieldErrors.loginId ? <span id="loginId-error">{fieldErrors.loginId}</span> : undefined}
        >
          <div className="relative">
            <User
              size={16}
              strokeWidth={1.8}
              className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-muted"
              aria-hidden
            />
            <Input
              id="loginId"
              name="loginId"
              ref={loginIdRef}
              value={loginId}
              onChange={(event) => {
                setLoginId(event.target.value);
                clearErrors();
              }}
              placeholder="请输入学号或管理员账号"
              autoComplete="username"
              autoCapitalize="none"
              spellCheck={false}
              aria-invalid={fieldErrors.loginId ? true : undefined}
              aria-describedby={fieldErrors.loginId ? 'loginId-error' : undefined}
              className="min-h-11"
              style={{ paddingLeft: '2.5rem' }}
            />
          </div>
        </Field>

        <Field
          label="登录密码"
          htmlFor="password"
          error={fieldErrors.password ? <span id="password-error">{fieldErrors.password}</span> : undefined}
        >
          <div className="relative">
            <Lock
              size={16}
              strokeWidth={1.8}
              className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-muted"
              aria-hidden
            />
            <Input
              id="password"
              name="password"
              ref={passwordRef}
              type={showPassword ? 'text' : 'password'}
              value={password}
              onChange={(event) => {
                setPassword(event.target.value);
                clearErrors();
              }}
              placeholder="请输入登录密码"
              autoComplete="current-password"
              aria-invalid={fieldErrors.password ? true : undefined}
              aria-describedby={fieldErrors.password ? 'password-error' : undefined}
              className="min-h-11"
              style={{ paddingLeft: '2.5rem', paddingRight: '3rem' }}
            />
            <button
              type="button"
              onClick={() => setShowPassword((value) => !value)}
              aria-label={showPassword ? '隐藏密码' : '显示密码'}
              aria-pressed={showPassword}
              className="absolute right-1.5 top-1/2 grid h-9 w-9 -translate-y-1/2 place-items-center rounded-full text-muted transition hover:bg-ink/5 hover:text-ink"
            >
              {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
            </button>
          </div>
        </Field>

        <div className="flex items-center justify-between gap-3 pt-0.5">
          <label className="inline-flex min-h-8 cursor-pointer select-none items-center gap-2 text-[12px] text-ink-soft">
            <input
              type="checkbox"
              checked={remember}
              onChange={(event) => setRemember(event.target.checked)}
              className="h-4 w-4 cursor-pointer rounded border-line-strong accent-crimson-600"
            />
            记住学号
          </label>
          <span className="text-[11px] text-muted">公共设备上请取消勾选</span>
        </div>

        <Button
          type="submit"
          variant="primary"
          size="lg"
          loading={submitting}
          icon={!submitting ? <ArrowRight size={17} /> : undefined}
          className="min-h-12 w-full"
        >
          {submitting ? '正在进入拾集…' : '登录拾集'}
        </Button>
      </form>

      <div className="mt-4 flex flex-wrap items-center justify-between gap-x-3 gap-y-1.5 rounded-2xl border border-line/80 bg-cream/55 px-3.5 py-2.5">
        <div className="flex min-w-0 items-start gap-2 text-[11.5px] leading-relaxed text-ink-soft/80">
          <Sparkles size={14} className="mt-0.5 shrink-0 text-gold" aria-hidden />
          <span>
            第一次来拾集？注册即赠{' '}
            <strong className="font-semibold text-ink">{formatPoints(POINT_RULES.signupBonus)} 积分</strong> 迎新礼。
          </span>
        </div>
        <Link
          to={registerTo}
          className="shrink-0 text-[12px] font-semibold text-crimson-700 hover:underline"
          style={{ color: '#7e1523' }}
        >
          注册账号
        </Link>
      </div>

      {/* ------------------------------ Demo accounts ------------------------------ */}
      <div className="my-6 flex items-center gap-3" aria-hidden>
        <span className="h-px flex-1 bg-line" />
        <span className="eyebrow no-rule text-[10px] text-muted/80">演示账号 · 一键体验</span>
        <span className="h-px flex-1 bg-line" />
      </div>

      <div className="mb-2.5 flex flex-wrap items-center justify-between gap-x-2 gap-y-1">
        <p className="inline-flex items-start gap-1.5 text-[11px] leading-relaxed text-muted">
          <Info size={12} className="mt-0.5 shrink-0" aria-hidden />
          课程演示环境 · 模拟学号密码，不接学校统一认证
        </p>
        <span className="text-[10.5px] text-muted/80">点击卡片填入，或直接体验</span>
      </div>

      <div className="space-y-2">
        {DEMO_ACCOUNTS.map((account, index) => {
          const Icon = DEMO_ICONS[index] ?? User;
          const filled = demoTouched && loginId === account.loginId && password === account.password;
          const pending = demoPending === account.loginId;
          return (
            <div
              key={account.loginId}
              className={cn(
                'flex items-center gap-2 rounded-[18px] border p-2 pl-2.5 transition-colors',
                filled ? 'border-crimson-200 bg-crimson-50/45' : 'border-line bg-card/70 hover:border-line-strong hover:bg-card',
              )}
            >
              <button
                type="button"
                onClick={() => fillDemo(account)}
                disabled={submitting}
                aria-label={`填入${account.label}账号（${account.name}）`}
                className="flex min-w-0 flex-1 items-center gap-2.5 rounded-[13px] px-1 py-1.5 text-left disabled:cursor-not-allowed disabled:opacity-70"
              >
                <span className={cn('grid h-8 w-8 shrink-0 place-items-center rounded-[10px]', DEMO_TONES[index] ?? DEMO_TONES[0])}>
                  <Icon size={15} strokeWidth={1.9} aria-hidden />
                </span>
                <span className="min-w-0 flex-1">
                  <span className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                    <span className="text-[11px] font-semibold tracking-wide text-ink">{account.label}</span>
                    <span className="text-[11px] text-muted">{account.name}</span>
                  </span>
                  <span className="mt-0.5 block font-mono text-[12px] font-medium tracking-tight text-ink-soft">
                    {account.loginId}
                  </span>
                  <span className="mt-0.5 block text-[10.5px] leading-[1.55] text-muted">{account.hint}</span>
                </span>
              </button>
              <button
                type="button"
                onClick={() => void handleDemo(account)}
                disabled={submitting}
                aria-label={`一键体验${account.label}账号`}
                className="inline-flex h-9 shrink-0 items-center gap-1 rounded-full border border-crimson-100 bg-crimson-50/80 px-3 text-[11.5px] font-semibold text-crimson-700 transition hover:border-crimson-200 hover:bg-crimson-100 disabled:cursor-not-allowed disabled:opacity-60"
              >
                {pending ? (
                  <LoaderCircle size={13} className="animate-spin" aria-hidden />
                ) : (
                  <ArrowRight size={13} aria-hidden />
                )}
                {pending ? '登录中' : '一键体验'}
              </button>
            </div>
          );
        })}
      </div>

      <p className="mt-4 text-center text-[10.5px] leading-relaxed text-muted/80">
        登录即表示你了解拾集是课程演示项目，积分不可充值、提现或转让。
      </p>
    </AuthFrame>
  );
}
