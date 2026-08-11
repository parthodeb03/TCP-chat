document.addEventListener("DOMContentLoaded", () => {
    // ============================================================
    // BASIC CONFIG
    // ============================================================

    const csrfToken = document
        .querySelector('meta[name="csrf-token"]')
        ?.getAttribute("content");

    const currentUsername =
        document.querySelector(".me")?.textContent.trim() || "";

    // Reliable current-user info, from the app-data JSON block
    // (the sidebar user list does NOT include the current user,
    // so we can't rely on finding ourselves in .user-item elements)
    let appData = {};
    try {
        appData = JSON.parse(
            document.getElementById("app-data")?.textContent || "{}"
        );
    } catch (e) {
        console.error("Failed to parse app-data:", e);
    }
    const currentUserId = Number(appData.myId);

    // ============================================================
    // DOM ELEMENTS
    // ============================================================

    const userList = document.getElementById("userList");
    const groupList = document.getElementById("groupList");

    const userSearch = document.getElementById("userSearch");

    const messages = document.getElementById("messages");
    const messageInput = document.getElementById("messageInput");
    const sendButton = document.getElementById("sendButton");
    const inputBar = document.getElementById("inputBar");

    const headerName = document.getElementById("headerName");
    const headerStatus = document.getElementById("headerStatus");
    const headerAvatar = document.getElementById("headerAvatar");

    const groupMembers = document.getElementById("groupMembers");
    const headerActions = document.getElementById("headerActions");
    const groupInfoBtn = document.getElementById("groupInfoBtn");

    const typingIndicator =
        document.getElementById("typingIndicator");

    const connStatus =
        document.getElementById("connStatus");

    // Tabs
    const tabChats = document.getElementById("tabChats");
    const tabGroups = document.getElementById("tabGroups");

    const chatsTab = document.getElementById("chats-tab");
    const groupsTab = document.getElementById("groups-tab");

    // Create group
    const createGroupBtn =
        document.getElementById("createGroupBtn");

    const closeCreateModal =
        document.getElementById("closeCreateModal");

    const cancelCreateBtn =
        document.getElementById("cancelCreateBtn");

    const confirmCreateBtn =
        document.getElementById("confirmCreateBtn");

    const groupNameInput =
        document.getElementById("groupNameInput");

    const memberSelectList =
        document.getElementById("memberSelectList");

    // Group info
    const closeInfoModal =
        document.getElementById("closeInfoModal");

    const closeInfoBtn =
        document.getElementById("closeInfoBtn");

    const infoMembersList =
        document.getElementById("infoMembersList");

    const groupInfoTitle =
        document.getElementById("groupInfoTitle");

    const addMemberRow =
        document.getElementById("addMemberRow");

    const addMemberSelect =
        document.getElementById("addMemberSelect");

    const addMemberBtn =
        document.getElementById("addMemberBtn");

    const deleteGroupBtn =
        document.getElementById("deleteGroupBtn");

    // Account settings
    const accountSettingsBtn =
        document.getElementById("accountSettingsBtn");

    const accountModal =
        document.getElementById("accountModal");

    const closeAccountModal =
        document.getElementById("closeAccountModal");

    const cancelAccountBtn =
        document.getElementById("cancelAccountBtn");

    const saveAccountBtn =
        document.getElementById("saveAccountBtn");

    const accountName =
        document.getElementById("accountName");

    const accountEmail =
        document.getElementById("accountEmail");

    const accountUsername =
        document.getElementById("accountUsername");

    const accountNewPassword =
        document.getElementById("accountNewPassword");

    const accountConfirmPassword =
        document.getElementById("accountConfirmPassword");

    const accountCurrentPassword =
        document.getElementById("accountCurrentPassword");

    const accountError =
        document.getElementById("accountError");

    const accountSuccess =
        document.getElementById("accountSuccess");



    // ============================================================
    // CURRENT CHAT STATE
    // ============================================================

    let currentChat = null;

    /*
        currentChat:

        Direct:
        {
            type: "user",
            id: number,
            username: string
        }

        Group:
        {
            type: "group",
            id: number,
            name: string
        }
    */

    let typingTimeout = null;
    let outgoingTypingTimeout = null;
    let loadingMessages = false;


    // ============================================================
    // SOCKET.IO CONNECTION
    // ============================================================

    const socket = io({
        transports: ["polling", "websocket"],
        withCredentials: true
    });


    socket.on("connect", () => {
        console.log("Socket.IO connected:", socket.id);

        showConnectionStatus("Connected", false);

        // Re-open current chat after reconnect
        if (currentChat) {
            if (currentChat.type === "user") {
                socket.emit("open_chat", {
                    with: currentChat.username
                });
            }

            if (currentChat.type === "group") {
                socket.emit("join_group_room", {
                    group_id: currentChat.id
                });
            }
        }
    });


    socket.on("disconnect", () => {
        console.log("Socket.IO disconnected");

        showConnectionStatus(
            "Disconnected. Reconnecting...",
            true
        );
    });


    socket.on("connect_error", (error) => {
        console.error("Socket connection error:", error);

        showConnectionStatus(
            "Connection error",
            true
        );
    });


    // ============================================================
    // CONNECTION STATUS
    // ============================================================

    function showConnectionStatus(text, show) {
        if (!connStatus) return;

        connStatus.textContent = text;

        if (show) {
            connStatus.classList.remove("hidden");
        } else {
            connStatus.classList.add("hidden");
        }
    }


    // ============================================================
    // TABS
    // ============================================================

    if (tabChats) {
        tabChats.addEventListener("click", () => {

            tabChats.classList.add("active");
            tabGroups.classList.remove("active");

            chatsTab.classList.add("active");
            groupsTab.classList.remove("active");
        });
    }


    if (tabGroups) {
        tabGroups.addEventListener("click", () => {

            tabGroups.classList.add("active");
            tabChats.classList.remove("active");

            groupsTab.classList.add("active");
            chatsTab.classList.remove("active");
        });
    }


    // ============================================================
    // USER SEARCH
    // ============================================================

    if (userSearch) {
        userSearch.addEventListener("input", () => {

            const search =
                userSearch.value.trim().toLowerCase();

            const users =
                document.querySelectorAll(".user-item");

            users.forEach(user => {

                const username =
                    user.dataset.username?.toLowerCase() || "";

                if (username.includes(search)) {
                    user.style.display = "";
                } else {
                    user.style.display = "none";
                }
            });
        });
    }


    // ============================================================
    // DIRECT USER CLICK
    // ============================================================

    if (userList) {

        userList.addEventListener("click", event => {

            const userItem =
                event.target.closest(".user-item");

            if (!userItem) return;

            const userId =
                parseInt(userItem.dataset.userId, 10);

            const username =
                userItem.dataset.username ||
                userItem.dataset.name;

            if (!userId || !username) {
                console.error("Invalid user:", userItem);
                return;
            }

            openDirectChat(userId, username);
        });
    }


    // ============================================================
    // GROUP CLICK
    // ============================================================

    if (groupList) {

        groupList.addEventListener("click", event => {

            const groupItem =
                event.target.closest(".group-item");

            if (!groupItem) return;

            const groupId =
                parseInt(groupItem.dataset.groupId, 10);

            const groupName =
                groupItem.dataset.groupName ||
                groupItem.dataset.name;

            if (!groupId || !groupName) {
                console.error("Invalid group:", groupItem);
                return;
            }

            openGroupChat(groupId, groupName);
        });
    }


    // ============================================================
    // OPEN DIRECT CHAT
    // ============================================================

    async function openDirectChat(userId, username) {

        console.log(
            "Opening direct chat:",
            userId,
            username
        );

        // Leave previous group
        if (
            currentChat &&
            currentChat.type === "group"
        ) {
            socket.emit("leave_group_room", {
                group_id: currentChat.id
            });
        }

        // Tell backend who we're chatting with
        socket.emit("open_chat", {
            with: username
        });

        currentChat = {
            type: "user",
            id: userId,
            username: username
        };

        // Header
        headerName.textContent = username;

        headerStatus.textContent =
            getUserStatus(username);

        headerAvatar.textContent =
            username.charAt(0).toUpperCase();

        headerAvatar.classList.remove("hidden");

        groupMembers.classList.add("hidden");
        headerActions.classList.add("hidden");

        // Enable input
        enableMessageInput();

        // Highlight selected user
        document.querySelectorAll(".user-item")
            .forEach(item => item.classList.remove("active"));

        const selected =
            document.querySelector(
                `.user-item[data-user-id="${userId}"]`
            );

        if (selected) {
            selected.classList.add("active");
        }

        // Load messages
        await loadDirectMessages(userId);

        // Focus input
        messageInput.focus();
    }


    // ============================================================
    // OPEN GROUP CHAT
    // ============================================================

    async function openGroupChat(groupId, groupName) {

        console.log(
            "Opening group:",
            groupId,
            groupName
        );

        // Leave previous group
        if (
            currentChat &&
            currentChat.type === "group"
        ) {
            socket.emit("leave_group_room", {
                group_id: currentChat.id
            });
        }

        currentChat = {
            type: "group",
            id: groupId,
            name: groupName
        };

        socket.emit("join_group_room", {
            group_id: groupId
        });

        headerName.textContent = groupName;

        headerStatus.textContent = "Group";

        headerAvatar.textContent = "👥";
        headerAvatar.classList.remove("hidden");

        groupMembers.classList.remove("hidden");
        headerActions.classList.remove("hidden");

        enableMessageInput();

        // Highlight selected group
        document.querySelectorAll(".group-item")
            .forEach(item =>
                item.classList.remove("active")
            );

        const selected =
            document.querySelector(
                `.group-item[data-group-id="${groupId}"]`
            );

        if (selected) {
            selected.classList.add("active");
        }

        await loadGroupMessages(groupId);

        await loadGroupMembers(groupId);

        messageInput.focus();
    }


    // ============================================================
    // ENABLE INPUT
    // ============================================================

    function enableMessageInput() {

        if (!inputBar || !messageInput || !sendButton) {
            console.error("Message input elements missing");
            return;
        }

        inputBar.classList.remove("hidden");

        messageInput.disabled = false;
        sendButton.disabled = false;

        messageInput.removeAttribute("disabled");
        sendButton.removeAttribute("disabled");

        messageInput.placeholder =
            "Type a message...";

        console.log("Message input ENABLED");
    }


    // ============================================================
    // DISABLE INPUT
    // ============================================================

    function disableMessageInput() {

        if (!messageInput || !sendButton) return;

        messageInput.disabled = true;
        sendButton.disabled = true;

        messageInput.value = "";
    }


    // ============================================================
    // SEND MESSAGE BUTTON
    // ============================================================

    if (sendButton) {

        sendButton.addEventListener("click", event => {

            event.preventDefault();

            sendCurrentMessage();
        });
    }


    // ============================================================
    // ENTER TO SEND
    // ============================================================

    if (messageInput) {

        messageInput.addEventListener("keydown", event => {

            if (event.key === "Enter") {

                event.preventDefault();

                sendCurrentMessage();
            }
        });
    }


    // ============================================================
    // SEND CURRENT MESSAGE
    // ============================================================

    function sendCurrentMessage() {

        if (!currentChat) {
            console.warn("No chat selected");
            return;
        }

        const content =
            messageInput.value.trim();

        if (!content) return;

        if (content.length > 2000) {
            alert("Message is too long.");
            return;
        }

        if (!socket.connected) {
            showConnectionStatus(
                "Not connected to server",
                true
            );
            return;
        }

        // Disable temporarily to prevent duplicate clicks
        sendButton.disabled = true;

        if (currentChat.type === "user") {

            socket.emit("send_message", {

                receiver_id:
                    currentChat.id,

                receiver_name:
                    currentChat.username,

                content: content
            });
        }

        else if (currentChat.type === "group") {

            socket.emit("send_group_message", {

                group_id:
                    currentChat.id,

                content: content
            });
        }

        messageInput.value = "";

        setTimeout(() => {

            if (messageInput) {
                messageInput.disabled = false;
            }

            if (sendButton) {
                sendButton.disabled = false;
            }

            messageInput.focus();

        }, 100);
    }


    // ============================================================
    // RECEIVE DIRECT MESSAGE
    // ============================================================

    socket.on("receive_message", message => {

        console.log(
            "Received direct message:",
            message
        );

        if (!currentChat) return;

        if (currentChat.type !== "user") return;

        const belongsToCurrentChat =
            (
                message.sender_id === currentChat.id ||
                message.receiver_id === currentChat.id
            );

        if (!belongsToCurrentChat) {
            return;
        }

        addDirectMessage(message);

        scrollToBottom();

        hideTyping();
    });


    // ============================================================
    // RECEIVE GROUP MESSAGE
    // ============================================================

    socket.on(
        "receive_group_message",
        message => {

            console.log(
                "Received group message:",
                message
            );

            if (!currentChat) return;

            if (currentChat.type !== "group") return;

            if (
                Number(message.group_id) !==
                Number(currentChat.id)
            ) {
                return;
            }

            addGroupMessage(message);

            scrollToBottom();

            hideTyping();
        }
    );


    // ============================================================
    // LOAD DIRECT MESSAGES
    // ============================================================

    async function loadDirectMessages(userId) {

        if (loadingMessages) return;

        loadingMessages = true;

        showLoadingMessages();

        try {

            const response =
                await fetch(
                    `/api/messages/${userId}?page=1&per_page=100`,
                    {
                        method: "GET",
                        credentials: "same-origin"
                    }
                );

            if (!response.ok) {

                const error =
                    await response.json()
                        .catch(() => ({}));

                throw new Error(
                    error.error ||
                    "Failed to load messages"
                );
            }

            const data =
                await response.json();

            messages.innerHTML = "";

            if (!Array.isArray(data) || data.length === 0) {

                showEmptyMessages(
                    "No messages yet. Say hello! 👋"
                );

            } else {

                data.forEach(message => {

                    addDirectMessage(
                        message,
                        false
                    );
                });

                scrollToBottom();
            }

        } catch (error) {

            console.error(
                "Load direct messages error:",
                error
            );

            showEmptyMessages(
                "Failed to load messages."
            );

        } finally {

            loadingMessages = false;
        }
    }


    // ============================================================
    // LOAD GROUP MESSAGES
    // ============================================================

    async function loadGroupMessages(groupId) {

        if (loadingMessages) return;

        loadingMessages = true;

        showLoadingMessages();

        try {

            const response =
                await fetch(
                    `/api/groups/${groupId}/messages?page=1&per_page=100`,
                    {
                        method: "GET",
                        credentials: "same-origin"
                    }
                );

            if (!response.ok) {

                const error =
                    await response.json()
                        .catch(() => ({}));

                throw new Error(
                    error.error ||
                    "Failed to load group messages"
                );
            }

            const data =
                await response.json();

            messages.innerHTML = "";

            if (!Array.isArray(data) || data.length === 0) {

                showEmptyMessages(
                    "No messages yet. Start the conversation! 👋"
                );

            } else {

                data.forEach(message => {

                    addGroupMessage(
                        message,
                        false
                    );
                });

                scrollToBottom();
            }

        } catch (error) {

            console.error(
                "Load group messages error:",
                error
            );

            showEmptyMessages(
                "Failed to load group messages."
            );

        } finally {

            loadingMessages = false;
        }
    }


    // ============================================================
    // ADD DIRECT MESSAGE TO UI
    // ============================================================

    function addDirectMessage(message, scroll = true) {

        if (!messages) return;

        const wrapper =
            document.createElement("div");

        const isMine =
            Number(message.sender_id) ===
            getCurrentUserId();

        wrapper.className =
            `message-wrapper ${isMine ? "sent" : "received"}`;

        wrapper.dataset.messageId =
            message.id;

        const bubble =
            document.createElement("div");

        bubble.className = "message-bubble";

        bubble.textContent =
            message.content || "";

        const meta =
            document.createElement("div");

        meta.className = "message-meta";

        const time =
            document.createElement("span");

        time.textContent =
            formatTime(
                message.timestamp
            );

        meta.appendChild(time);

        if (isMine && message.is_read) {

            const read =
                document.createElement("span");

            read.className = "read-status";

            read.textContent = " ✓✓";

            meta.appendChild(read);
        }

        wrapper.appendChild(bubble);
        wrapper.appendChild(meta);

        messages.appendChild(wrapper);

        if (scroll) {
            scrollToBottom();
        }
    }


    // ============================================================
    // ADD GROUP MESSAGE
    // ============================================================

    function addGroupMessage(message, scroll = true) {

        if (!messages) return;

        const wrapper =
            document.createElement("div");

        const isMine =
            Number(message.sender_id) ===
            getCurrentUserId();

        wrapper.className =
            `message-wrapper ${isMine ? "sent" : "received"}`;

        wrapper.dataset.messageId =
            message.id;

        if (!isMine) {

            const sender =
                document.createElement("div");

            sender.className =
                "message-sender";

            sender.textContent =
                message.sender_name || "User";

            wrapper.appendChild(sender);
        }

        const bubble =
            document.createElement("div");

        bubble.className = "message-bubble";

        bubble.textContent =
            message.content || "";

        const meta =
            document.createElement("div");

        meta.className =
            "message-meta";

        meta.textContent =
            formatTime(message.timestamp);

        wrapper.appendChild(bubble);
        wrapper.appendChild(meta);

        messages.appendChild(wrapper);

        if (scroll) {
            scrollToBottom();
        }
    }


    // ============================================================
    // GET CURRENT USER ID
    // ============================================================

    function getCurrentUserId() {
        return currentUserId;
    }


    // ============================================================
    // LOAD USER STATUS
    // ============================================================

    function getUserStatus(username) {

        const status =
            document.getElementById(
                `status-${CSS.escape(username)}`
            );

        if (status) {
            return status.textContent.trim();
        }

        return "offline";
    }


    // ============================================================
    // PRESENCE
    // ============================================================

    socket.on("presence", data => {

        if (!data || !data.username) {
            return;
        }

        updateUserPresence(
            data.username,
            data.status
        );

        if (
            currentChat &&
            currentChat.type === "user" &&
            currentChat.username === data.username
        ) {
            headerStatus.textContent =
                data.status;
        }
    });


    socket.on("presence_sync", data => {

        if (!data || !Array.isArray(data.online)) {
            return;
        }

        data.online.forEach(username => {

            updateUserPresence(
                username,
                "online"
            );
        });
    });


    function updateUserPresence(
        username,
        status
    ) {

        const dot =
            document.getElementById(
                `dot-${CSS.escape(username)}`
            );

        const statusElement =
            document.getElementById(
                `status-${CSS.escape(username)}`
            );

        if (dot) {

            if (status === "online") {
                dot.classList.add("online");
            } else {
                dot.classList.remove("online");
            }
        }

        if (statusElement) {
            statusElement.textContent =
                status;
        }
    }


    // ============================================================
    // TYPING - DIRECT
    // ============================================================

    if (messageInput) {

        messageInput.addEventListener(
            "input",
            () => {

                if (!currentChat) return;

                if (
                    !messageInput.value.trim()
                ) {
                    return;
                }

                // Throttle: only send a typing event once every 2 seconds,
                // not on every keystroke. Each event triggers a DB check
                // server-side, and spamming it can exhaust the connection pool.
                if (outgoingTypingTimeout) return;

                if (
                    currentChat.type === "user"
                ) {

                    socket.emit(
                        "typing",
                        {
                            receiver_name:
                                currentChat.username
                        }
                    );
                }

                if (
                    currentChat.type === "group"
                ) {

                    socket.emit(
                        "group_typing",
                        {
                            group_id:
                                currentChat.id
                        }
                    );
                }

                outgoingTypingTimeout =
                    setTimeout(
                        () => {
                            outgoingTypingTimeout = null;
                        },
                        2000
                    );
            }
        );
    }


    socket.on("typing", data => {

        if (!currentChat) return;

        if (
            currentChat.type !== "user"
        ) {
            return;
        }

        if (
            data.sender_name !==
            currentChat.username
        ) {
            return;
        }

        showTyping(
            `${data.sender_name} is typing...`
        );

        clearTimeout(typingTimeout);

        typingTimeout =
            setTimeout(
                hideTyping,
                1500
            );
    });


    socket.on(
        "group_typing",
        data => {

            if (!currentChat) return;

            if (
                currentChat.type !== "group"
            ) {
                return;
            }

            if (
                Number(data.group_id) !==
                Number(currentChat.id)
            ) {
                return;
            }

            if (
                data.sender_name ===
                currentUsername
            ) {
                return;
            }

            showTyping(
                `${data.sender_name} is typing...`
            );

            clearTimeout(typingTimeout);

            typingTimeout =
                setTimeout(
                    hideTyping,
                    1500
                );
        }
    );


    function showTyping(text) {

        if (!typingIndicator) return;

        typingIndicator.textContent =
            text;

        typingIndicator.classList.add(
            "visible"
        );
    }


    function hideTyping() {

        if (!typingIndicator) return;

        typingIndicator.textContent = "";

        typingIndicator.classList.remove(
            "visible"
        );
    }


    // ============================================================
    // GROUP MEMBERS
    // ============================================================

    async function loadGroupMembers(groupId) {

        try {

            const response =
                await fetch(
                    `/api/groups/${groupId}/members`,
                    {
                        credentials:
                            "same-origin"
                    }
                );

            if (!response.ok) {
                return;
            }

            const members =
                await response.json();

            if (!Array.isArray(members)) {
                return;
            }

            if (groupMembers) {

                groupMembers.textContent =
                    `${members.length} member${
                        members.length === 1
                            ? ""
                            : "s"
                    }`;
            }

        } catch (error) {

            console.error(
                "Load group members error:",
                error
            );
        }
    }


    // ============================================================
    // GROUP INFO
    // ============================================================

    if (groupInfoBtn) {

        groupInfoBtn.addEventListener(
            "click",
            async () => {

                if (!currentChat) return;

                if (
                    currentChat.type !== "group"
                ) {
                    return;
                }

                await showGroupInfo(
                    currentChat.id,
                    currentChat.name
                );
            }
        );
    }


    let currentGroupMembers = [];

    async function showGroupInfo(
        groupId,
        groupName
    ) {

        try {

            const response =
                await fetch(
                    `/api/groups/${groupId}/members`,
                    {
                        credentials:
                            "same-origin"
                    }
                );

            if (!response.ok) {

                alert(
                    "Unable to load group members."
                );

                return;
            }

            const members =
                await response.json();

            currentGroupMembers = members;

            const isOwner = members.some(
                m =>
                    Number(m.id) === currentUserId &&
                    m.role === "owner"
            );

            groupInfoTitle.textContent =
                groupName;

            infoMembersList.innerHTML = "";

            members.forEach(member => {

                const row =
                    document.createElement("div");

                row.className =
                    "info-member";

                const avatar =
                    document.createElement("div");

                avatar.className =
                    "avatar";

                avatar.textContent =
                    member.username
                        .charAt(0)
                        .toUpperCase();

                const name =
                    document.createElement("span");

                name.textContent =
                    member.username;

                row.appendChild(avatar);
                row.appendChild(name);

                if (
                    member.role === "owner"
                ) {

                    const role =
                        document.createElement("span");

                    role.className =
                        "member-role";

                    role.textContent =
                        "Owner";

                    row.appendChild(role);
                }

                // Owner can remove anyone else from the group
                if (
                    isOwner &&
                    Number(member.id) !== currentUserId
                ) {

                    const removeBtn =
                        document.createElement("button");

                    removeBtn.type = "button";
                    removeBtn.className = "remove-member-btn";
                    removeBtn.textContent = "Remove";
                    removeBtn.dataset.userId = member.id;

                    removeBtn.addEventListener(
                        "click",
                        () => removeGroupMember(
                            groupId,
                            member.id,
                            member.username,
                            groupName
                        )
                    );

                    row.appendChild(removeBtn);
                }

                infoMembersList.appendChild(
                    row
                );
            });

            // Add-member row: owner only, and only if there's
            // someone left who isn't already in the group
            if (addMemberRow && addMemberSelect) {

                const memberIds = new Set(
                    members.map(m => Number(m.id))
                );

                const available =
                    (appData.allUsers || []).filter(
                        u => !memberIds.has(Number(u.id))
                    );

                if (isOwner && available.length > 0) {

                    addMemberSelect.innerHTML = "";

                    available.forEach(u => {

                        const opt =
                            document.createElement("option");

                        opt.value = u.id;
                        opt.textContent = u.username;

                        addMemberSelect.appendChild(opt);
                    });

                    addMemberRow.classList.remove("hidden");

                } else {

                    addMemberRow.classList.add("hidden");
                }
            }

            if (deleteGroupBtn) {

                deleteGroupBtn.classList.toggle(
                    "hidden",
                    !isOwner
                );
            }

            openModal(
                document.getElementById(
                    "groupInfoModal"
                )
            );

        } catch (error) {

            console.error(
                "Group info error:",
                error
            );
        }
    }


    async function removeGroupMember(
        groupId,
        userId,
        username,
        groupName
    ) {

        if (
            !confirm(
                `Remove ${username} from the group?`
            )
        ) {
            return;
        }

        try {

            const response =
                await fetch(
                    `/api/groups/${groupId}/members/${userId}`,
                    {
                        method: "DELETE",
                        credentials: "same-origin",
                        headers: {
                            "X-CSRF-Token": csrfToken
                        }
                    }
                );

            if (!response.ok) {

                const err = await response.json().catch(() => ({}));

                alert(
                    err.error ||
                        "Failed to remove member."
                );

                return;
            }

            await showGroupInfo(groupId, groupName);

        } catch (error) {

            console.error(
                "Remove member error:",
                error
            );

            alert(
                "Failed to remove member."
            );
        }
    }


    if (addMemberBtn) {

        addMemberBtn.addEventListener(
            "click",
            async () => {

                if (
                    !currentChat ||
                    currentChat.type !== "group" ||
                    !addMemberSelect ||
                    !addMemberSelect.value
                ) {
                    return;
                }

                const groupId = currentChat.id;
                const groupName = currentChat.name;

                try {

                    const response =
                        await fetch(
                            `/api/groups/${groupId}/members`,
                            {
                                method: "POST",
                                credentials: "same-origin",
                                headers: {
                                    "Content-Type": "application/json",
                                    "X-CSRF-Token": csrfToken
                                },
                                body: JSON.stringify({
                                    user_id: Number(
                                        addMemberSelect.value
                                    )
                                })
                            }
                        );

                    if (!response.ok) {

                        const err =
                            await response.json().catch(() => ({}));

                        alert(
                            err.error ||
                                "Failed to add member."
                        );

                        return;
                    }

                    await showGroupInfo(groupId, groupName);

                } catch (error) {

                    console.error(
                        "Add member error:",
                        error
                    );

                    alert(
                        "Failed to add member."
                    );
                }
            }
        );
    }


    if (deleteGroupBtn) {

        deleteGroupBtn.addEventListener(
            "click",
            async () => {

                if (
                    !currentChat ||
                    currentChat.type !== "group"
                ) {
                    return;
                }

                if (
                    !confirm(
                        "Delete this group and all its messages? This cannot be undone."
                    )
                ) {
                    return;
                }

                const groupId = currentChat.id;

                try {

                    const response =
                        await fetch(
                            `/api/groups/${groupId}`,
                            {
                                method: "DELETE",
                                credentials: "same-origin",
                                headers: {
                                    "X-CSRF-Token": csrfToken
                                }
                            }
                        );

                    if (!response.ok) {

                        const err =
                            await response.json().catch(() => ({}));

                        alert(
                            err.error ||
                                "Failed to delete group."
                        );

                        return;
                    }

                    closeModal(
                        document.getElementById(
                            "groupInfoModal"
                        )
                    );

                    // The group_deleted socket event (emitted by the
                    // server) handles removing it from the sidebar
                    // and clearing the chat area.

                } catch (error) {

                    console.error(
                        "Delete group error:",
                        error
                    );

                    alert(
                        "Failed to delete group."
                    );
                }
            }
        );
    }



    // ============================================================
    // CREATE GROUP
    // ============================================================

    if (createGroupBtn) {

        createGroupBtn.addEventListener(
            "click",
            () => {

                openModal(
                    document.getElementById(
                        "createGroupModal"
                    )
                );
            }
        );
    }


    if (closeCreateModal) {

        closeCreateModal.addEventListener(
            "click",
            () => {

                closeModal(
                    document.getElementById(
                        "createGroupModal"
                    )
                );
            }
        );
    }


    if (cancelCreateBtn) {

        cancelCreateBtn.addEventListener(
            "click",
            () => {

                closeModal(
                    document.getElementById(
                        "createGroupModal"
                    )
                );
            }
        );
    }


    if (confirmCreateBtn) {

        confirmCreateBtn.addEventListener(
            "click",
            createGroup
        );
    }


    async function createGroup() {

        const name =
            groupNameInput.value.trim();

        if (!name) {

            alert(
                "Please enter a group name."
            );

            groupNameInput.focus();

            return;
        }

        const selected =
            Array.from(
                memberSelectList.querySelectorAll(
                    'input[type="checkbox"]:checked'
                )
            );

        const memberIds =
            selected.map(
                checkbox =>
                    Number(checkbox.value)
            );

        if (memberIds.length < 1) {

            alert(
                "Please select at least one member."
            );

            return;
        }

        confirmCreateBtn.disabled = true;

        try {

            const response =
                await fetch(
                    "/api/groups",
                    {
                        method: "POST",

                        credentials:
                            "same-origin",

                        headers: {
                            "Content-Type":
                                "application/json",

                            "X-CSRF-Token":
                                csrfToken
                        },

                        body: JSON.stringify({
                            name: name,
                            member_ids:
                                memberIds
                        })
                    }
                );

            const result =
                await response.json();

            if (!response.ok) {

                throw new Error(
                    result.error ||
                    "Failed to create group"
                );
            }

            closeModal(
                document.getElementById(
                    "createGroupModal"
                )
            );

            groupNameInput.value = "";

            selected.forEach(
                checkbox => {
                    checkbox.checked = false;
                }
            );

            addGroupToSidebar(
                result.group_id,
                result.name
            );

            openGroupChat(
                result.group_id,
                result.name
            );

        } catch (error) {

            console.error(
                "Create group error:",
                error
            );

            alert(
                error.message ||
                "Failed to create group."
            );

        } finally {

            confirmCreateBtn.disabled =
                false;
        }
    }


    // ============================================================
    // ADD NEW GROUP TO SIDEBAR
    // ============================================================

    function addGroupToSidebar(
        groupId,
        groupName
    ) {

        const empty =
            document.getElementById(
                "emptyGroupsMsg"
            );

        if (empty) {
            empty.remove();
        }

        const group =
            document.createElement("div");

        group.className =
            "group-item";

        group.dataset.id =
            groupId;

        group.dataset.groupId =
            groupId;

        group.dataset.name =
            groupName;

        group.dataset.groupName =
            groupName;

        group.dataset.type =
            "group";

        group.innerHTML = `
            <div class="avatar group-avatar">
                👥
            </div>

            <div class="user-info">
                <div class="uname"></div>
                <div class="ustatus">
                    ${escapeHtml(currentUsername)}'s group
                </div>
            </div>
        `;

        group.querySelector(".uname")
            .textContent = groupName;

        groupList.appendChild(group);
    }


    // ============================================================
    // MODALS
    // ============================================================

    function openModal(modal) {

        if (!modal) return;

        modal.classList.add("active");
        modal.classList.remove("hidden");

        modal.style.display = "flex";
    }


    function closeModal(modal) {

        if (!modal) return;

        modal.classList.remove("active");
        modal.classList.add("hidden");

        modal.style.display = "none";
    }


    if (closeInfoModal) {

        closeInfoModal.addEventListener(
            "click",
            () => {

                closeModal(
                    document.getElementById(
                        "groupInfoModal"
                    )
                );
            }
        );
    }


    if (closeInfoBtn) {

        closeInfoBtn.addEventListener(
            "click",
            () => {

                closeModal(
                    document.getElementById(
                        "groupInfoModal"
                    )
                );
            }
        );
    }


    // ============================================================
    // SHOW / HIDE PASSWORD (account modal)
    // ============================================================

    document.querySelectorAll(".show-password-checkbox").forEach(checkbox => {

        checkbox.addEventListener("change", () => {

            const targetId = checkbox.getAttribute("data-target");
            const input = document.getElementById(targetId);

            if (!input) return;

            input.type = checkbox.checked ? "text" : "password";
        });
    });


    // ============================================================
    // ACCOUNT SETTINGS
    // ============================================================

    function resetAccountForm() {

        if (accountError) {
            accountError.classList.add("hidden");
            accountError.textContent = "";
        }

        if (accountSuccess) {
            accountSuccess.classList.add("hidden");
            accountSuccess.textContent = "";
        }

        if (accountNewPassword) accountNewPassword.value = "";
        if (accountConfirmPassword) accountConfirmPassword.value = "";
        if (accountCurrentPassword) accountCurrentPassword.value = "";
    }

    if (accountSettingsBtn) {

        accountSettingsBtn.addEventListener(
            "click",
            async () => {

                try {

                    const response =
                        await fetch(
                            "/api/account",
                            { credentials: "same-origin" }
                        );

                    if (!response.ok) {

                        alert(
                            "Unable to load account details."
                        );

                        return;
                    }

                    const account =
                        await response.json();

                    resetAccountForm();

                    if (accountName) accountName.value = account.name || "";
                    if (accountEmail) accountEmail.value = account.email || "";
                    if (accountUsername) accountUsername.value = account.username || "";

                    openModal(accountModal);

                } catch (error) {

                    console.error(
                        "Load account error:",
                        error
                    );

                    alert(
                        "Unable to load account details."
                    );
                }
            }
        );
    }

    if (closeAccountModal) {

        closeAccountModal.addEventListener(
            "click",
            () => closeModal(accountModal)
        );
    }

    if (cancelAccountBtn) {

        cancelAccountBtn.addEventListener(
            "click",
            () => closeModal(accountModal)
        );
    }

    if (saveAccountBtn) {

        saveAccountBtn.addEventListener(
            "click",
            async () => {

                if (accountError) {
                    accountError.classList.add("hidden");
                    accountError.textContent = "";
                }
                if (accountSuccess) {
                    accountSuccess.classList.add("hidden");
                    accountSuccess.textContent = "";
                }

                const payload = {
                    name: accountName ? accountName.value.trim() : "",
                    email: accountEmail ? accountEmail.value.trim() : "",
                    username: accountUsername ? accountUsername.value.trim() : "",
                    new_password: accountNewPassword ? accountNewPassword.value : "",
                    confirm_new_password: accountConfirmPassword ? accountConfirmPassword.value : "",
                    current_password: accountCurrentPassword ? accountCurrentPassword.value : ""
                };

                if (!payload.current_password) {

                    if (accountError) {
                        accountError.textContent =
                            "Enter your current password to save changes.";
                        accountError.classList.remove("hidden");
                    }

                    return;
                }

                try {

                    const response =
                        await fetch(
                            "/api/account",
                            {
                                method: "PUT",
                                credentials: "same-origin",
                                headers: {
                                    "Content-Type": "application/json",
                                    "X-CSRF-Token": csrfToken
                                },
                                body: JSON.stringify(payload)
                            }
                        );

                    const result =
                        await response.json().catch(() => ({}));

                    if (!response.ok) {

                        if (accountError) {
                            accountError.textContent =
                                result.error || "Failed to update account.";
                            accountError.classList.remove("hidden");
                        }

                        return;
                    }

                    if (accountSuccess) {
                        accountSuccess.textContent =
                            "Account updated. Reloading...";
                        accountSuccess.classList.remove("hidden");
                    }

                    // Username may have changed, which affects socket
                    // room membership and presence tracking — the
                    // simplest safe fix is a full reload so a fresh
                    // session-backed connection is established.
                    setTimeout(() => {
                        window.location.reload();
                    }, 800);

                } catch (error) {

                    console.error(
                        "Update account error:",
                        error
                    );

                    if (accountError) {
                        accountError.textContent =
                            "Failed to update account.";
                        accountError.classList.remove("hidden");
                    }
                }
            }
        );
    }


    // Close modal when clicking background
    document.addEventListener(
        "click",
        event => {

            if (
                event.target.classList.contains(
                    "modal-overlay"
                )
            ) {

                closeModal(
                    event.target
                );
            }
        }
    );


    // ============================================================
    // GROUP DELETED
    // ============================================================

    socket.on(
        "group_deleted",
        data => {

            if (!data) return;

            const item =
                document.querySelector(
                    `.group-item[data-group-id="${data.group_id}"]`
                );

            if (item) {
                item.remove();
            }

            if (
                currentChat &&
                currentChat.type === "group" &&
                Number(currentChat.id) ===
                    Number(data.group_id)
            ) {

                currentChat = null;

                disableMessageInput();

                headerName.textContent =
                    "Select a chat to start messaging";

                headerStatus.textContent = "";

                headerAvatar.classList.add(
                    "hidden"
                );

                headerActions.classList.add(
                    "hidden"
                );

                groupMembers.classList.add(
                    "hidden"
                );

                messages.innerHTML = "";

                showEmptyMessages(
                    "This group has been deleted."
                );
            }
        }
    );


    // ============================================================
    // HELPERS
    // ============================================================

    function showLoadingMessages() {

        messages.innerHTML = `
            <div class="empty-state">
                <div class="empty-icon">⏳</div>
                <p>Loading messages...</p>
            </div>
        `;
    }


    function showEmptyMessages(text) {

        messages.innerHTML = "";

        const empty =
            document.createElement("div");

        empty.className =
            "empty-state";

        const icon =
            document.createElement("div");

        icon.className =
            "empty-icon";

        icon.textContent = "💬";

        const paragraph =
            document.createElement("p");

        paragraph.textContent = text;

        empty.appendChild(icon);
        empty.appendChild(paragraph);

        messages.appendChild(empty);
    }


    function scrollToBottom() {

        if (!messages) return;

        requestAnimationFrame(() => {

            messages.scrollTop =
                messages.scrollHeight;
        });
    }


    function formatTime(timestamp) {

        if (!timestamp) return "";

        const date =
            new Date(
                timestamp.replace(" ", "T")
            );

        if (Number.isNaN(date.getTime())) {
            return timestamp;
        }

        return date.toLocaleTimeString(
            [],
            {
                hour: "2-digit",
                minute: "2-digit"
            }
        );
    }


    function escapeHtml(value) {

        const div =
            document.createElement("div");

        div.textContent =
            value || "";

        return div.innerHTML;
    }


    // ============================================================
    // INITIAL STATE
    // ============================================================

    disableMessageInput();

    console.log(
        "ChatSphere JavaScript loaded successfully."
    );

});