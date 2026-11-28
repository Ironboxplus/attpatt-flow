import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "实验数据流",
  description: "Experiment lineage graph: question sets, answers, features, routers, reads",
};

// Sets the theme class before the first paint (no flash); the toggle stores the choice in localStorage.
const THEME_SCRIPT = `try{var t=localStorage.getItem("flow-theme");if(!t){t=matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light"}var d=document.documentElement;d.classList.toggle("dark",t==="dark");d.dataset.theme=t}catch(e){}`;

// Colour-vision simulation matrices (Machado et al. 2009, severity 1.0), used by the colour-blind screenshot check.
const DEUTAN = "0.367 0.861 -0.228 0 0 0.280 0.673 0.047 0 0 -0.012 0.043 0.969 0 0 0 0 0 1 0";
const PROTAN = "0.152 1.053 -0.205 0 0 0.115 0.786 0.099 0 0 -0.004 -0.048 1.052 0 0 0 0 0 1 0";

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="zh-CN" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_SCRIPT }} />
      </head>
      <body>
        {children}
        <svg width="0" height="0" aria-hidden style={{ position: "absolute" }}>
          <filter id="cvd-deutan"><feColorMatrix type="matrix" values={DEUTAN} /></filter>
          <filter id="cvd-protan"><feColorMatrix type="matrix" values={PROTAN} /></filter>
        </svg>
      </body>
    </html>
  );
}
