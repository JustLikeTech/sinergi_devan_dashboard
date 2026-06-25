/**
 * auth.js — Logika autentikasi (login, register, token management)
 *
 * Dipakai oleh:
 *   - login.html  (form login & register)
 *   - index.html  (cek auth, tampilkan user, logout)
 *
 * Token disimpan di localStorage agar persist antar sesi.
 * Backend URL default: http://localhost:8000
 */

// ---- Konfigurasi ----
const API_BASE = 'http://localhost:8000';

// ---- State ----
let selectedRole = 'user'; // 'user' | 'admin'

// ============================================================
// Token management (localStorage)
// ============================================================

function saveAuth(token, user) {
  localStorage.setItem('sawah_token', token);
  localStorage.setItem('sawah_user', JSON.stringify(user));
}

function getToken() {
  return localStorage.getItem('sawah_token');
}

function getUser() {
  try {
    const u = localStorage.getItem('sawah_user');
    return u ? JSON.parse(u) : null;
  } catch (e) {
    return null;
  }
}

function clearAuth() {
  localStorage.removeItem('sawah_token');
  localStorage.removeItem('sawah_user');
}

function isLoggedIn() {
  return !!getToken() && !!getUser();
}

// ============================================================
// Role toggle (login.html)
// ============================================================

function setRole(role) {
  selectedRole = role;
  document.querySelectorAll('.role-btn').forEach(function(btn) {
    btn.classList.toggle('active', btn.dataset.role === role);
  });
}

// ============================================================
// Tab toggle: Masuk / Daftar (login.html)
// ============================================================

function setTab(tab) {
  document.querySelectorAll('.tab-btn').forEach(function(btn) {
    btn.classList.toggle('active', btn.dataset.tab === tab);
  });
  document.querySelectorAll('.auth-form').forEach(function(form) {
    form.classList.remove('active');
  });
  var formId = tab === 'login' ? 'form-login' : 'form-register';
  var el = document.getElementById(formId);
  if (el) el.classList.add('active');

  // Clear error messages on tab switch
  clearMessages();
}

function clearMessages() {
  ['login-error', 'register-error', 'register-success'].forEach(function(id) {
    var el = document.getElementById(id);
    if (el) { el.textContent = ''; el.classList.remove('visible'); }
  });
}

function showError(id, msg) {
  var el = document.getElementById(id);
  if (el) { el.textContent = msg; el.classList.add('visible'); }
}

function showSuccess(id, msg) {
  var el = document.getElementById(id);
  if (el) { el.textContent = msg; el.classList.add('visible'); }
}

// ============================================================
// Login
// ============================================================

function doLogin() {
  clearMessages();

  var username = (document.getElementById('l-username').value || '').trim();
  var password = document.getElementById('l-password').value || '';

  if (!username) { showError('login-error', 'Username wajib diisi'); return; }
  if (!password) { showError('login-error', 'Password wajib diisi'); return; }

  var btn = document.getElementById('btn-login');
  btn.disabled = true;
  btn.querySelector('.btn-text').style.display = 'none';
  btn.querySelector('.btn-loading').style.display = 'inline';

  fetch(API_BASE + '/api/auth/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username: username, password: password })
  })
  .then(function(res) {
    if (!res.ok) {
      return res.json().then(function(data) {
        throw new Error(data.detail || 'Login gagal');
      });
    }
    return res.json();
  })
  .then(function(data) {
    // Simpan token + user data
    saveAuth(data.access_token, data.user);

    // Redirect ke dashboard
    window.location.href = 'index.html';
  })
  .catch(function(err) {
    showError('login-error', err.message || 'Terjadi kesalahan saat login');
    btn.disabled = false;
    btn.querySelector('.btn-text').style.display = 'inline';
    btn.querySelector('.btn-loading').style.display = 'none';
  });
}

// ============================================================
// Register
// ============================================================

function doRegister() {
  clearMessages();

  var fullName  = (document.getElementById('r-fullname').value || '').trim();
  var username  = (document.getElementById('r-username').value || '').trim();
  var email     = (document.getElementById('r-email').value || '').trim();
  var password  = document.getElementById('r-password').value || '';
  var password2 = document.getElementById('r-password2').value || '';

  // Validasi client-side
  if (!fullName) { showError('register-error', 'Nama lengkap wajib diisi'); return; }
  if (!username) { showError('register-error', 'Username wajib diisi'); return; }
  if (username.length < 3) { showError('register-error', 'Username minimal 3 karakter'); return; }
  if (!/^[a-zA-Z0-9_]+$/.test(username)) { showError('register-error', 'Username hanya boleh huruf, angka, dan underscore'); return; }
  if (!email) { showError('register-error', 'Email wajib diisi'); return; }
  if (!password) { showError('register-error', 'Password wajib diisi'); return; }
  if (password.length < 6) { showError('register-error', 'Password minimal 6 karakter'); return; }
  if (password !== password2) { showError('register-error', 'Konfirmasi password tidak cocok'); return; }

  var btn = document.getElementById('btn-register');
  btn.disabled = true;
  btn.querySelector('.btn-text').style.display = 'none';
  btn.querySelector('.btn-loading').style.display = 'inline';

  fetch(API_BASE + '/api/auth/register', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      username: username,
      email: email,
      password: password,
      full_name: fullName,
      role: selectedRole
    })
  })
  .then(function(res) {
    if (!res.ok) {
      return res.json().then(function(data) {
        throw new Error(data.detail || 'Registrasi gagal');
      });
    }
    return res.json();
  })
  .then(function(data) {
    // Registrasi berhasil — pindah ke tab login
    showSuccess('register-success', 'Akun berhasil dibuat! Silakan masuk.');

    // Clear register form
    ['r-fullname', 'r-username', 'r-email', 'r-password', 'r-password2'].forEach(function(id) {
      var el = document.getElementById(id);
      if (el) el.value = '';
    });

    btn.disabled = false;
    btn.querySelector('.btn-text').style.display = 'inline';
    btn.querySelector('.btn-loading').style.display = 'none';

    // Auto-switch ke login tab setelah 1.5 detik
    setTimeout(function() {
      setTab('login');
      // Pre-fill username di login form
      var loginUser = document.getElementById('l-username');
      if (loginUser) loginUser.value = data.username;
    }, 1500);
  })
  .catch(function(err) {
    showError('register-error', err.message || 'Terjadi kesalahan saat mendaftar');
    btn.disabled = false;
    btn.querySelector('.btn-text').style.display = 'inline';
    btn.querySelector('.btn-loading').style.display = 'none';
  });
}

// ============================================================
// Logout (dipanggil dari index.html)
// ============================================================

function doLogout() {
  clearAuth();
  window.location.href = 'login.html';
}

// ============================================================
// Auth check (dipanggil dari index.html saat load)
// ============================================================

function requireAuth() {
  if (!isLoggedIn()) {
    window.location.href = 'login.html';
    return false;
  }
  return true;
}

// ============================================================
// Enter key support (login.html)
// ============================================================

document.addEventListener('DOMContentLoaded', function() {
  // Login form: Enter key triggers login
  var lPass = document.getElementById('l-password');
  if (lPass) {
    lPass.addEventListener('keydown', function(e) {
      if (e.key === 'Enter') doLogin();
    });
  }
  var lUser = document.getElementById('l-username');
  if (lUser) {
    lUser.addEventListener('keydown', function(e) {
      if (e.key === 'Enter') doLogin();
    });
  }

  // Register form: Enter key on last field triggers register
  var rPass2 = document.getElementById('r-password2');
  if (rPass2) {
    rPass2.addEventListener('keydown', function(e) {
      if (e.key === 'Enter') doRegister();
    });
  }

  // If already logged in and on login page, redirect to dashboard
  if (window.location.pathname.includes('login.html') && isLoggedIn()) {
    window.location.href = 'index.html';
  }
});