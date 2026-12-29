// An open choice of the owner's about the view when a second panel opens:
// decision D-127 (D-181 item 3). A node that is only partly in sight when the
// panel opens may be pushed further out of sight by a pan that brings another
// node back ('free', as applied today), or it may not ('hold': its part in
// sight limits the pan like a node's whole box). 'hold' is built and tested;
// only the owner's answer changes this value.
export const PARTLY_IN_SIGHT: 'free' | 'hold' = 'free';
