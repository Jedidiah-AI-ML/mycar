import Link from "next/link";
import { RedirectIf } from "@/components/RedirectIf";

export default function Home() {
  return (
    <div className="space-y-8 py-6">
      <RedirectIf signedIn to="/garage" />
      <section className="space-y-3">
        <h1 className="text-3xl font-bold tracking-tight">Know what your car needs before it breaks down.</h1>
        <p className="text-lg text-slate-600">
          A small device in your car reads its health every drive. AutoCare explains it in plain language, tells you
          when a service is due, and warns you early when something starts to go wrong.
        </p>
      </section>
      <div className="flex flex-wrap gap-3">
        <Link href="/signup" className="rounded-lg bg-teal-700 px-5 py-3 font-medium text-white hover:bg-teal-800">
          Create an account
        </Link>
        <Link href="/login" className="rounded-lg border border-slate-300 bg-white px-5 py-3 font-medium hover:bg-slate-100">
          Log in
        </Link>
      </div>
    </div>
  );
}
