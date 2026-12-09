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
export const isMember = (group, username) => {
  const u = username.trim().toLowerCase();
  return group.members.some((m) => m.username.toLowerCase() === u);
};
