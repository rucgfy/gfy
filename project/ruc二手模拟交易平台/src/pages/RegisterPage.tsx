import { useRef, useState, type FormEvent } from 'react';
import { Link, Navigate, useNavigate, useSearchParams } from 'react-router-dom';
import { ArrowRight, Eye, EyeOff, Lock, MapPin, Sparkles, User } from 'lucide-react';
import { toast } from 'sonner';
import { CAMPUSES, DEGREES, GRADES, POINT_RULES, SCHOOLS } from '@shared/constants';
import { AuthFrame } from '@/components/account/AuthFrame';
import { safeRedirect } from '@/components/account/utils';
import { Alert, Button, Field, Input, Select } from '@/components/ui';
import { errorMessage } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { cn } from '@/lib/cn';
import { formatPoints } from '@/lib/format';

interface RegisterForm {
  studentNo: string;
  name: string;
  nickname: string;
  school: string;
  degree: string;
  grade: string;
  campus: string;
  password: string;
  confirmPassword: string;
}

type FieldName = keyof RegisterForm;
type RegisterErrors = Partial<Record<FieldName, string>>;

const FIELD_IDS: Record<FieldName, string> = {
  studentNo: 'reg-studentNo',
  name: 'reg-name',
  nickname: 'reg-nickname',
  school: 'reg-school',
  degree: 'reg-degree',
  grade: 'reg-grade',
  campus: 'reg-campus',
  password: 'reg-password',
  confirmPassword: 'reg-confirmPassword',
};

const FIELD_ORDER: FieldName[] = [
  'studentNo',
  'name',
  'nickname',
  'school',
  'degree',
  'grade',
  'campus',
  'password',
  'confirmPassword',
];

const EMPTY_FORM: RegisterForm = {
  studentNo: '',
  name: '',
  nickname: '',
  school: '',
  degree: '',
  grade: '',
  campus: '',
  password: '',
  confirmPassword: '',
};

function computeErrors(form: RegisterForm): RegisterErrors {
  const errors: RegisterErrors = {};
  const studentNo = form.studentNo.trim();
  if (!studentNo) errors.studentNo = '请填写学号';
  else if (!/^[A-Za-z0-9]{6,20}$/.test(studentNo)) errors.studentNo = '学号须为 6–20 位字母或数字';
  const name = form.name.trim();
  if (!name) errors.name = '请填写真实姓名';
  else if (name.length < 2 || name.length > 20) errors.name = '姓名长度应为 2–20 个字';
  const nickname = form.nickname.trim();
  if (!nickname) errors.nickname = '给自己起个昵称吧';
  else if (nickname.length < 2 || nickname.length > 16) errors.nickname = '昵称长度应为 2–16 个字';
  if (!form.school) errors.school = '请选择所在学院';
  if (!form.degree) errors.degree = '请选择学历层次';
  if (!form.grade) errors.grade = '请选择年级';
  if (!form.campus) errors.campus = '请选择所在校区';
  if (!form.password) errors.password = '请设置登录密码';
  else if (form.password.length < 6 || form.password.length > 64) errors.password = '密码长度须为 6–64 位';
  if (!form.confirmPassword) errors.confirmPassword = '请再次输入密码';
  else if (form.confirmPassword !== form.password) errors.confirmPassword = '两次输入的密码不一致';
  return errors;
}

function passwordStrength(password: string): { level: number; label: string; tone: string } {
  if (!password) return { level: 0, label: '', tone: '' };
  if (password.length < 6) return { level: 1, label: '太短', tone: 'bg-crimson-500' };
  const hasLetter = /[A-Za-z]/.test(password);
  const hasDigit = /\d/.test(password);
  const hasSymbol = /[^A-Za-z0-9]/.test(password);
  let score = 0;
  if (password.length >= 8) score += 1;
  if (hasLetter && hasDigit) score += 1;
  if (hasSymbol || password.length >= 12) score += 1;
  if (score <= 1) return { level: 1, label: '偏弱', tone: 'bg-crimson-500' };
  if (score === 2) return { level: 2, label: '适中', tone: 'bg-gold' };
  return { level: 3, label: '较强', tone: 'bg-sage' };
}

export default function RegisterPage() {
  const [searchParams] = useSearchParams();
  const redirect = safeRedirect(searchParams.get('redirect'));
  const navigate = useNavigate();
  const { user, loading, register } = useAuth();
  const loginTo = redirect ? `/login?redirect=${encodeURIComponent(redirect)}` : '/login';

  const [form, setForm] = useState<RegisterForm>(EMPTY_FORM);
  const [errors, setErrors] = useState<RegisterErrors>({});
  const [submitError, setSubmitError] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirm, setShowConfirm] = useState(false);
  const formRef = useRef<HTMLFormElement>(null);

  function updateField<K extends FieldName>(key: K, value: RegisterForm[K]) {
    const next = { ...form, [key]: value };
    setForm(next);
    setErrors((prev) => {
      const updated: RegisterErrors = { ...prev, [key]: undefined };
      if (key === 'password' && prev.confirmPassword && next.confirmPassword) {
        updated.confirmPassword = next.confirmPassword === value ? undefined : '两次输入的密码不一致';
      }
      return updated;
    });
    if (submitError) setSubmitError('');
  }

  function handleBlur(name: FieldName) {
    const all = computeErrors(form);
    if (errors[name] || all[name]) {
      setErrors((prev) => ({ ...prev, [name]: all[name] }));
    }
  }

  function focusField(name: FieldName) {
    const el = document.getElementById(FIELD_IDS[name]);
    if (!el) return;
    el.focus({ preventScroll: true });
    el.scrollIntoView({ block: 'center', behavior: 'smooth' });
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting) return;
    const next = computeErrors(form);
    setErrors(next);
    const first = FIELD_ORDER.find((key) => next[key]);
    if (first) {
      setSubmitError('');
      toast.error('还有信息没有填写完整，请检查标红的项目');
      requestAnimationFrame(() => focusField(first));
      return;
    }
    setSubmitting(true);
    setSubmitError('');
    try {
      const created = await register({
        studentNo: form.studentNo.trim(),
        name: form.name.trim(),
        nickname: form.nickname.trim(),
        password: form.password,
        school: form.school,
        degree: form.degree as (typeof DEGREES)[number],
        grade: form.grade,
        campus: form.campus as (typeof CAMPUSES)[number],
      });
      toast.success(
        `欢迎加入拾集，${created.nickname}！${formatPoints(POINT_RULES.signupBonus)} 积分迎新礼已到账`,
      );
      navigate(redirect ?? '/', { replace: true });
    } catch (err) {
      const message = errorMessage(err);
      setSubmitError(message);
      toast.error(message);
      if (/学号/.test(message)) {
        setErrors((prev) => ({ ...prev, studentNo: message }));
        requestAnimationFrame(() => focusField('studentNo'));
      } else if (/昵称/.test(message)) {
        setErrors((prev) => ({ ...prev, nickname: message }));
      } else if (/姓名/.test(message)) {
        setErrors((prev) => ({ ...prev, name: message }));
      } else if (/密码/.test(message)) {
        setErrors((prev) => ({ ...prev, password: message }));
      }
    } finally {
      setSubmitting(false);
    }
  }

  // A signed-in visitor has no business on the registration form.
  if (!loading && user && !submitting) {
    return <Navigate to={redirect ?? '/'} replace />;
  }

  const strength = passwordStrength(form.password);

  return (
    <AuthFrame switchText="已经拥有账号？" switchLabel="直接登录" switchTo={loginTo} wide>
      <div className="animate-rise">
        <p className="eyebrow no-rule text-[10.5px]">JOIN SHIJI · 加入拾集</p>
        <h1 className="mt-3 font-serif text-[30px] font-bold leading-[1.28] tracking-tight text-ink sm:text-[36px]">
          把闲置交出去，
          <br className="sm:hidden" />
          让好物再走一程。
        </h1>
        <p className="mt-3 text-[13px] leading-[1.85] text-ink-soft/80">
          填写学籍信息，创建你的拾集账号。几分钟就好，第一件好物也许正在等你。
        </p>
      </div>

      <div className="mt-4 flex items-start gap-2.5 rounded-2xl border border-gold-soft bg-gold-soft/40 px-3.5 py-3 text-[12px] leading-relaxed text-[#6f5229]">
        <Sparkles size={15} className="mt-0.5 shrink-0 text-gold" aria-hidden />
        <p>
          注册即赠{' '}
          <strong className="font-semibold text-ink">{formatPoints(POINT_RULES.signupBonus)} 积分</strong>{' '}
          迎新礼。学号仅用于模拟身份与登录，不收集身份证号等真实敏感信息，也不接入学校统一认证。
        </p>
      </div>

      {submitError ? (
        <div role="alert" className="animate-fade-in mt-4">
          <Alert tone="error">
            <p className="font-semibold">注册没有完成</p>
            <p className="mt-0.5">{submitError}</p>
            <p className="mt-1 text-[12px] text-crimson-700/80">
              如果学号已被使用，可以直接返回登录；其他信息修改后重试即可。
            </p>
          </Alert>
        </div>
      ) : null}

      <form ref={formRef} onSubmit={handleSubmit} noValidate className="mt-5 space-y-3.5">
        <div className="flex items-center gap-2.5 pt-0.5">
          <span className="font-serif text-[12px] font-bold tracking-[0.14em] text-crimson-700">01</span>
          <span className="text-[12px] font-semibold tracking-[0.08em] text-ink">学籍信息</span>
          <span className="h-px flex-1 bg-line" />
          <span className="text-[10.5px] text-muted">将展示在你的个人主页</span>
        </div>

        <div className="grid gap-x-4 gap-y-3.5 sm:grid-cols-2">
          <Field
            label="学号"
            htmlFor={FIELD_IDS.studentNo}
            required
            error={errors.studentNo}
            hint="6–20 位字母或数字，同时作为登录账号"
          >
            <div className="relative">
              <User
                size={15}
                strokeWidth={1.8}
                className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-muted"
                aria-hidden
              />
              <Input
                id={FIELD_IDS.studentNo}
                name="studentNo"
                value={form.studentNo}
                onChange={(event) => updateField('studentNo', event.target.value)}
                onBlur={() => handleBlur('studentNo')}
                placeholder="例如 2024200999"
                autoComplete="username"
                autoCapitalize="none"
                spellCheck={false}
                maxLength={20}
                aria-invalid={errors.studentNo ? true : undefined}
                style={{ paddingLeft: '2.5rem' }}
              />
            </div>
          </Field>

          <Field label="姓名" htmlFor={FIELD_IDS.name} required error={errors.name} hint="仅用于课程演示，请使用虚构姓名">
            <Input
              id={FIELD_IDS.name}
              name="name"
              value={form.name}
              onChange={(event) => updateField('name', event.target.value)}
              onBlur={() => handleBlur('name')}
              placeholder="例如 林知夏"
              autoComplete="name"
              maxLength={20}
              aria-invalid={errors.name ? true : undefined}
            />
          </Field>

          <Field label="昵称" htmlFor={FIELD_IDS.nickname} required error={errors.nickname} hint="2–16 个字，会展示在发布与评价里">
            <Input
              id={FIELD_IDS.nickname}
              name="nickname"
              value={form.nickname}
              onChange={(event) => updateField('nickname', event.target.value)}
              onBlur={() => handleBlur('nickname')}
              placeholder="例如 知夏"
              autoComplete="nickname"
              maxLength={16}
              aria-invalid={errors.nickname ? true : undefined}
            />
          </Field>

          <Field label="学院" htmlFor={FIELD_IDS.school} required error={errors.school}>
            <Select
              id={FIELD_IDS.school}
              name="school"
              value={form.school}
              onChange={(event) => updateField('school', event.target.value)}
              onBlur={() => handleBlur('school')}
              aria-invalid={errors.school ? true : undefined}
            >
              <option value="">请选择学院</option>
              {SCHOOLS.map((school) => (
                <option key={school} value={school}>
                  {school}
                </option>
              ))}
            </Select>
          </Field>

          <Field label="学历层次" htmlFor={FIELD_IDS.degree} required error={errors.degree}>
            <Select
              id={FIELD_IDS.degree}
              name="degree"
              value={form.degree}
              onChange={(event) => updateField('degree', event.target.value)}
              onBlur={() => handleBlur('degree')}
              aria-invalid={errors.degree ? true : undefined}
            >
              <option value="">请选择学历层次</option>
              {DEGREES.map((degree) => (
                <option key={degree} value={degree}>
                  {degree}
                </option>
              ))}
            </Select>
          </Field>

          <Field label="年级" htmlFor={FIELD_IDS.grade} required error={errors.grade}>
            <Select
              id={FIELD_IDS.grade}
              name="grade"
              value={form.grade}
              onChange={(event) => updateField('grade', event.target.value)}
              onBlur={() => handleBlur('grade')}
              aria-invalid={errors.grade ? true : undefined}
            >
              <option value="">请选择年级</option>
              {GRADES.map((grade) => (
                <option key={grade} value={grade}>
                  {grade}
                </option>
              ))}
            </Select>
          </Field>

          <fieldset className="sm:col-span-2">
            <legend className="field-label">
              所在校区
              <span className="text-crimson-600">*</span>
            </legend>
            <div
              id={FIELD_IDS.campus}
              tabIndex={-1}
              role="radiogroup"
              aria-label="所在校区"
              aria-invalid={errors.campus ? true : undefined}
              aria-describedby={errors.campus ? 'reg-campus-error' : undefined}
              className="grid grid-cols-2 gap-2 sm:grid-cols-4"
            >
              {CAMPUSES.map((campus) => {
                const selected = form.campus === campus;
                return (
                  <button
                    key={campus}
                    type="button"
                    role="radio"
                    aria-checked={selected}
                    onClick={() => updateField('campus', campus)}
                    className={cn(
                      'inline-flex min-h-11 items-center justify-center gap-1 whitespace-nowrap rounded-[13px] border px-1.5 py-2 text-[11.5px] font-medium transition sm:gap-1.5 sm:px-2 sm:text-[12px]',
                      selected
                        ? 'border-crimson-600 bg-crimson-50 text-crimson-700 shadow-[inset_0_0_0_1px_rgba(155,28,44,.2)]'
                        : 'border-line bg-card/80 text-ink-soft hover:border-line-strong hover:bg-card',
                    )}
                  >
                    <MapPin
                      size={13}
                      className={selected ? 'text-crimson-600' : 'text-muted'}
                      aria-hidden
                    />
                    {campus}
                  </button>
                );
              })}
            </div>
            {errors.campus ? (
              <p id="reg-campus-error" className="field-error">
                {errors.campus}
              </p>
            ) : (
              <p className="field-hint">面交与推荐内容会优先按校区展示，入学后可随时调整。</p>
            )}
          </fieldset>
        </div>

        <div className="flex items-center gap-2.5 pt-2">
          <span className="font-serif text-[12px] font-bold tracking-[0.14em] text-crimson-700">02</span>
          <span className="text-[12px] font-semibold tracking-[0.08em] text-ink">账号安全</span>
          <span className="h-px flex-1 bg-line" />
          <span className="text-[10.5px] text-muted">学号即登录账号</span>
        </div>

        <div className="grid gap-x-4 gap-y-3.5 sm:grid-cols-2">
          <Field
            label="登录密码"
            htmlFor={FIELD_IDS.password}
            required
            error={errors.password}
            hint="6–64 位，建议混合字母与数字"
          >
            <div className="relative">
              <Lock
                size={15}
                strokeWidth={1.8}
                className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-muted"
                aria-hidden
              />
              <Input
                id={FIELD_IDS.password}
                name="password"
                type={showPassword ? 'text' : 'password'}
                value={form.password}
                onChange={(event) => updateField('password', event.target.value)}
                onBlur={() => handleBlur('password')}
                placeholder="至少 6 位"
                autoComplete="new-password"
                maxLength={64}
                aria-invalid={errors.password ? true : undefined}
                style={{ paddingLeft: '2.5rem', paddingRight: '3rem' }}
              />
              <button
                type="button"
                onClick={() => setShowPassword((value) => !value)}
                aria-label={showPassword ? '隐藏密码' : '显示密码'}
                aria-pressed={showPassword}
                className="absolute right-0.5 top-1/2 grid h-10 w-10 -translate-y-1/2 place-items-center rounded-full text-muted transition hover:bg-ink/5 hover:text-ink"
              >
                {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
              </button>
            </div>
            {form.password ? (
              <div className="mt-2 flex items-center gap-2" aria-live="polite">
                <span className="flex flex-1 gap-1" aria-hidden>
                  {[1, 2, 3].map((step) => (
                    <span
                      key={step}
                      className={cn(
                        'h-1 flex-1 rounded-full transition-colors',
                        step <= strength.level ? strength.tone : 'bg-line',
                      )}
                    />
                  ))}
                </span>
                <span className="shrink-0 text-[10.5px] text-muted">强度：{strength.label}</span>
              </div>
            ) : null}
          </Field>

          <Field
            label="确认密码"
            htmlFor={FIELD_IDS.confirmPassword}
            required
            error={errors.confirmPassword}
            hint="请再输入一次上面的密码"
          >
            <div className="relative">
              <Lock
                size={15}
                strokeWidth={1.8}
                className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-muted"
                aria-hidden
              />
              <Input
                id={FIELD_IDS.confirmPassword}
                name="confirmPassword"
                type={showConfirm ? 'text' : 'password'}
                value={form.confirmPassword}
                onChange={(event) => updateField('confirmPassword', event.target.value)}
                onBlur={() => handleBlur('confirmPassword')}
                placeholder="再次输入密码"
                autoComplete="new-password"
                maxLength={64}
                aria-invalid={errors.confirmPassword ? true : undefined}
                style={{ paddingLeft: '2.5rem', paddingRight: '3rem' }}
              />
              <button
                type="button"
                onClick={() => setShowConfirm((value) => !value)}
                aria-label={showConfirm ? '隐藏确认密码' : '显示确认密码'}
                aria-pressed={showConfirm}
                className="absolute right-0.5 top-1/2 grid h-10 w-10 -translate-y-1/2 place-items-center rounded-full text-muted transition hover:bg-ink/5 hover:text-ink"
              >
                {showConfirm ? <EyeOff size={16} /> : <Eye size={16} />}
              </button>
            </div>
          </Field>
        </div>

        <div className="pt-1">
          <Button
            type="submit"
            variant="primary"
            size="lg"
            loading={submitting}
            icon={!submitting ? <ArrowRight size={17} /> : undefined}
            className="min-h-12 w-full"
          >
            {submitting ? '正在创建账号…' : '注册并进入拾集'}
          </Button>
        </div>

        <p className="text-center text-[10.5px] leading-relaxed text-muted/85">
          注册即表示你了解拾集是课程演示项目，积分不可充值、提现或转让。
          <br className="sm:hidden" />
          已有账号？
          <Link
            to={loginTo}
            className="link-underline ml-1 font-semibold text-crimson-700"
            style={{ color: '#7e1523' }}
          >
            直接登录
          </Link>
        </p>
      </form>
    </AuthFrame>
  );
}
