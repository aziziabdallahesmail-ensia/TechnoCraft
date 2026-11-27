import { ArrowLeft, Printer } from "lucide-react";
import ReactMarkdown from "react-markdown";
import { Link, useParams } from "react-router-dom";
import { useApi } from "../api";
import { Loading } from "../components/ui";

export default function Brief() {
  const { id } = useParams();
  const { data } = useApi(`/merchants/${id}/brief`);
  return (
    <div className="mx-auto max-w-3xl px-6 py-8">
      <div className="no-print mb-6 flex justify-between">
        <Link to={`/merchants/${id}`} className="btn"><ArrowLeft size={14} /> Back to merchant</Link>
        <button className="btn-primary" onClick={() => window.print()}><Printer size={14} /> Print / save as PDF</button>
      </div>
      {!data ? <Loading /> : (
        <article className="card p-8 text-sm leading-relaxed [&_h1]:text-xl [&_h1]:font-semibold [&_h2]:mt-5 [&_h2]:mb-1 [&_h2]:text-base [&_h2]:font-semibold [&_li]:ml-5 [&_li]:list-disc [&_p]:my-1">
          <ReactMarkdown>{data.markdown}</ReactMarkdown>
        </article>
      )}
    </div>
  );
}
