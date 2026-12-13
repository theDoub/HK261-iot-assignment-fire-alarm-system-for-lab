/**
 * types/auth.ts — Authentication domain types (mirrors be AuthResponse / UserResponse).
 */

export interface LoginPayload {
  email: string;
  password: string;
}

export interface RegisterPayload {
  /** be UserRegistrationRequest.fullName */
  fullName: string;
  email: string;
  password: string;
}

export interface AuthResponse {
  accessToken: string;
  tokenType: string;
  user: UserProfile;
}

export interface UserProfile {
  userId: string;
  email: string;
  fullName: string;
  phone?: string | null;
  role: 'ADMIN' | 'USER';
  createdAt?: string;
  updatedAt?: string;
}
