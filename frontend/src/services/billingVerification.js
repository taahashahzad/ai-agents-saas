// Verification links often open in another tab. Both the user profile and
// the signed token used by the API can still contain the previous state.
export async function refreshBillingIdentity(auth) {
  const user = auth.currentUser;
  if (!user) throw new Error('Sign in again to check your account.');
  await user.reload();
  if (auth.currentUser !== user) throw new Error('Your signed-in account changed.');
  await user.getIdToken(true);
  if (auth.currentUser !== user) throw new Error('Your signed-in account changed.');
}
