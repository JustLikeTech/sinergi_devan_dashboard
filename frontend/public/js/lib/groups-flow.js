// Pure rules for Kelompok Tani membership.
export function groupActions(group, meId) {
  const leader = group.my_role === 'leader';
  return {
    canAdd: leader,
    canRemove: (member) => leader || member.user_id === meId,
    canLeave: true,
  };
}

// Client-side duplicate check; the server stays authoritative (it answers already_member).
// Usernames are stored lowercase and the server matches exactly, so input is normalised before use.
export const normalizeUsername = (s) => s.trim().toLowerCase();
export const isMember = (group, username) => {
  const u = normalizeUsername(username);
  return group.members.some((m) => m.username === u);
};
