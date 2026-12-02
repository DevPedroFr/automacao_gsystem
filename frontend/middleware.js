import { NextResponse } from 'next/server';

const AUTH_COOKIE_NAME = 'apd_session';

function hasSessionToken(request) {
  const token = request.cookies.get(AUTH_COOKIE_NAME)?.value;
  return typeof token === 'string' && token.split('.').length === 3;
}

function mustChangePassword(request) {
  const token = request.cookies.get(AUTH_COOKIE_NAME)?.value;
  if (!token || token.split('.').length !== 3) return false;

  try {
    const encodedPayload = token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/');
    const payload = JSON.parse(atob(encodedPayload.padEnd(Math.ceil(encodedPayload.length / 4) * 4, '=')));
    return payload.must_change_password === true;
  } catch {
    return false;
  }
}

export function middleware(request) {
  const { pathname } = request.nextUrl;
  const hasToken = hasSessionToken(request);
  const passwordChangeRequired = mustChangePassword(request);

  // 1. Rotas públicas liberadas sem autenticação (para clientes visualizarem sites gerados)
  if (
    pathname.startsWith('/login') ||
    pathname.startsWith('/api/auth') ||
    pathname.includes('/lp-preview') || // Permite que leads visualizem a LP gerada
    pathname.startsWith('/site/') ||    // Páginas públicas de clientes
    pathname.startsWith('/p/') ||       // Páginas públicas de clientes
    pathname.startsWith('/_next') ||
    pathname.startsWith('/favicon.ico') ||
    pathname.match(/\.(png|jpg|jpeg|svg|webp|ico|css|js|html)$/)
  ) {
    // Se já estiver logado e tentar acessar /login, manda pro dashboard
    if (pathname === '/login') {
      if (hasToken) {
        if (passwordChangeRequired) {
          return NextResponse.redirect(new URL('/change-password', request.url));
        }
        return NextResponse.redirect(new URL('/', request.url));
      }
    }
    return NextResponse.next();
  }

  // 2. Verificar se o usuário possui cookie de sessão válido
  if (!hasToken) {
    // Se for chamada de API interna, responde 401
    if (pathname.startsWith('/api')) {
      return NextResponse.json(
        { error: 'unauthorized', message: 'Acesso restrito. Faça login para continuar.' },
        { status: 401 }
      );
    }

    // Se for navegação de página, redireciona para a tela de login
    const loginUrl = new URL('/login', request.url);
    loginUrl.searchParams.set('redirect', pathname);
    return NextResponse.redirect(loginUrl);
  }

  if (
    passwordChangeRequired
    && pathname !== '/change-password'
    && pathname !== '/api/auth'
    && !(pathname === '/api/backend/auth/change-password' && request.method === 'POST')
  ) {
    if (pathname.startsWith('/api')) {
      return NextResponse.json(
        { error: 'password_change_required', message: 'Altere sua senha antes de continuar.' },
        { status: 403 },
      );
    }
    return NextResponse.redirect(new URL('/change-password', request.url));
  }

  return NextResponse.next();
}

export const config = {
  matcher: ['/((?!_next/static|_next/image|favicon.ico).*)'],
};
