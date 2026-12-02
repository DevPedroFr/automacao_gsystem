import { ExternalLink } from 'lucide-react';

const NOT_FOUND = 'Não identificado';

function text(value) {
  if (value == null) return '';
  return String(value).trim();
}

function safeSourceUrl(value) {
  const url = text(value);
  try {
    const parsedUrl = new URL(url);
    return ['http:', 'https:'].includes(parsedUrl.protocol) ? url : '';
  } catch {
    return '';
  }
}

function SourceLink({ value }) {
  const url = safeSourceUrl(value);
  if (!url) return <span>{text(value) || NOT_FOUND}</span>;

  return (
    <a
      href={url}
      target="_blank"
      rel="noopener noreferrer"
      className="inline-flex items-center gap-1 text-cyan-400 hover:text-cyan-300"
    >
      Abrir fonte
      <ExternalLink size={13} />
    </a>
  );
}

export default function CompanyResearchDetails({ research, leadPhone }) {
  const data = research && typeof research === 'object' ? research : {};
  const directPhone = data.telefone_diretor && typeof data.telefone_diretor === 'object'
    ? data.telefone_diretor
    : {};
  const otherPhones = Array.isArray(data.outros_telefones)
    ? data.outros_telefones.filter((phone) => phone && typeof phone === 'object')
    : (Array.isArray(data.telefones) ? data.telefones : [])
      .map((numero) => ({ numero, tipo: 'telefone', fonte: '' }));
  const legacyPhones = [
    data.responsible_business_phone,
    data.company_phone,
    data.public_business_phone,
  ].filter(Boolean);
  const renderedPhones = [
    text(directPhone.numero),
    ...otherPhones.map((phone) => text(phone.numero)),
    ...legacyPhones.map(text),
  ].filter(Boolean);
  const existingLeadPhone = text(leadPhone);
  const steps = Array.isArray(data.etapas_feitas) ? data.etapas_feitas.map(text).filter(Boolean) : [];
  const fields = [
    ['Empresa', data.empresa ?? data.company_name],
    ['CNPJ', data.cnpj],
    ['Diretor / sócio', data.diretor ?? data.responsible_name],
    ['Cargo', data.cargo ?? data.responsible_role],
    ['E-mail do diretor', data.email_diretor],
    ['Confiança', data.confianca],
  ];

  return (
    <div className="space-y-5">
      <dl className="grid gap-3 sm:grid-cols-2">
        {fields.map(([label, value]) => (
          <div key={label} className="rounded-xl border border-gray-700/50 bg-gray-950/40 p-4">
            <dt className="text-xs font-semibold uppercase tracking-wide text-gray-400">
              {label}
            </dt>
            <dd className="mt-2 break-words text-sm text-gray-100">{text(value) || NOT_FOUND}</dd>
          </div>
        ))}
      </dl>

      <section className="rounded-xl border border-gray-700/50 bg-gray-950/40 p-4">
        <h3 className="text-xs font-semibold uppercase tracking-wide text-gray-400">Telefone direto</h3>
        {directPhone.numero ? (
          <div className="mt-2 space-y-2">
            <a
              href={`tel:${text(directPhone.numero).replace(/[^\d+]/g, '')}`}
              className="text-sm font-semibold text-cyan-300 hover:text-cyan-200"
            >
              {text(directPhone.numero)}
            </a>
            <p className="text-sm text-gray-300">{text(directPhone.evidencia) || NOT_FOUND}</p>
            <p className="text-xs text-gray-400">
              Fonte: <SourceLink value={directPhone.fonte} />
            </p>
          </div>
        ) : (
          <p className="mt-2 text-sm text-gray-400">{NOT_FOUND}</p>
        )}
        {existingLeadPhone && !renderedPhones.includes(existingLeadPhone) && (
          <p className="mt-3 text-xs text-gray-500">
            Telefone já cadastrado no lead: {existingLeadPhone}
          </p>
        )}
      </section>

      <section className="rounded-xl border border-gray-700/50 bg-gray-950/40 p-4">
        <h3 className="text-xs font-semibold uppercase tracking-wide text-gray-400">
          Outros telefones (não identificados como diretos)
        </h3>
        {otherPhones.length ? (
          <ul className="mt-2 space-y-3">
            {otherPhones.map((phone, index) => (
              <li key={`${text(phone.numero)}-${index}`} className="text-sm">
                <a
                  href={`tel:${text(phone.numero).replace(/[^\d+]/g, '')}`}
                  className="text-sm font-medium text-cyan-300 hover:text-cyan-200"
                >
                  {text(phone.numero) || NOT_FOUND}
                </a>
                <span className="ml-2 text-xs text-gray-400">{text(phone.tipo)}</span>
                {phone.fonte && (
                  <p className="mt-1 text-xs text-gray-400">
                    Fonte: <SourceLink value={phone.fonte} />
                  </p>
                )}
              </li>
            ))}
          </ul>
        ) : (
          <p className="mt-2 text-sm text-gray-400">{NOT_FOUND}</p>
        )}
      </section>

      {steps.length > 0 && (
        <section className="rounded-xl border border-gray-700/50 bg-gray-950/40 p-4">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-gray-400">
            Etapas executadas
          </h3>
          <ul className="mt-2 flex flex-wrap gap-2">
            {steps.map((step) => (
              <li key={step} className="rounded-full bg-gray-800 px-3 py-1 text-xs text-gray-200">
                {step}
              </li>
            ))}
          </ul>
        </section>
      )}

      {Array.isArray(data.fontes) && data.fontes.length > 0 && (
        <section className="rounded-xl border border-gray-700/50 bg-gray-950/40 p-4">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-gray-400">Fontes</h3>
          <ul className="mt-2 space-y-2">
            {data.fontes.map((source) => {
              const url = typeof source === 'string' ? source : source?.url;
              const title = typeof source === 'string' ? source : source?.title;
              return (
                <li key={text(url)}>
                  <span className="mr-2 text-sm text-gray-300">{text(title) || text(url)}</span>
                  <SourceLink value={url} />
                </li>
              );
            })}
          </ul>
        </section>
      )}

      {Array.isArray(data.sources) && data.sources.length > 0 && (
        <section className="rounded-xl border border-gray-700/50 bg-gray-950/40 p-4">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-gray-400">Fontes públicas</h3>
          <ul className="mt-2 space-y-2">
            {data.sources.map((source) => (
              <li key={text(source?.url)}>
                <span className="mr-2 text-sm text-gray-300">{text(source?.title) || text(source?.url)}</span>
                <SourceLink value={source?.url} />
              </li>
            ))}
          </ul>
        </section>
      )}
      {!data.fontes && !data.sources && (
        <section className="rounded-xl border border-gray-700/50 bg-gray-950/40 p-4">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-gray-400">
            Fontes do telefone
          </h3>
          <p className="mt-2 text-sm text-gray-300">
            {directPhone.fonte ? <SourceLink value={directPhone.fonte} /> : NOT_FOUND}
          </p>
        </section>
      )}
    </div>
  );
}
