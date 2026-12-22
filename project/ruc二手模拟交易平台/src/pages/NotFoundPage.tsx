import { Link } from 'react-router-dom';
import { ArrowLeft, Compass } from 'lucide-react';
import { Logo } from '@/components/Logo';

export default function NotFoundPage() {
  return (
    <div className="flex min-h-[62vh] items-center justify-center px-5 py-16">
      <div className="relative w-full max-w-xl text-center">
        <div className="mx-auto mb-7 flex h-16 w-16 items-center justify-center rounded-[22px] border border-line bg-card shadow-[0_18px_40px_-28px_rgba(58,36,20,.55)]">
          <Logo hideSub />
        </div>
        <p className="font-serif text-[96px] font-bold leading-none tracking-tighter text-ink/[0.08] sm:text-[128px]">404</p>
        <h1 className="-mt-8 font-serif text-[28px] font-bold tracking-tight text-ink sm:-mt-10 sm:text-[34px]">
          这页好物，好像已经被人先一步带走了。
        </h1>
        <p className="mx-auto mt-4 max-w-md text-sm leading-relaxed text-muted">
          你访问的页面不存在，或者已经被下架。不如回到校园集市，看看还有哪些好物正在等待下一位主人。
        </p>
        <div className="mt-8 flex flex-wrap items-center justify-center gap-3">
          <Link to="/" className="btn btn-secondary">
            <ArrowLeft size={15} /> 回到首页
          </Link>
          <Link to="/browse" className="btn btn-primary">
            <Compass size={15} /> 去逛闲置
          </Link>
        </div>
        <p className="mt-10 font-serif text-[12px] tracking-[0.18em] text-muted/60">拾集 RUC · 404 · NOT FOUND</p>
      </div>
    </div>
  );
}
